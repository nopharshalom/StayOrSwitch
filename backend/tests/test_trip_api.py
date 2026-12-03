"""End-to-end contract checks using real Python scoring and a fake feed source."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from algo.tests.test_baseline import NOW, alert, request, route, snapshot, stamp, static_data, trip
from backend.api import create_app
from data.delay_profiles import ProfileEstimator
from stayorswitch.app_evaluation import evaluate_app


class Evidence:
    estimator = ProfileEstimator("data/artifacts/october-2026-profiles-full-train.json.gz")

    def __init__(self):
        self.request = request([route(), route("alternative", "G")])
        self.feeds = [
            snapshot([trip(departure=360, arrival=1450)]),
            snapshot([trip("alt", "G", departure=300, arrival=800)], feed="g"),
            snapshot(feed="subway-alerts"),
        ]
        for route_info in self.request["itineraries"]:
            route_info["legs"][1]["transit"]["headsign"] = "Uptown"

    def candidates(self, origin, destination):
        return {"request": deepcopy(self.request),
                "issues": [{"code": "MISSING_TRANSFER_WALK", "route_index": 2}]}

    def evidence(self, _):
        return static_data(), self.feeds


class TripApiTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.time = NOW
        self.evidence = Evidence()
        self.sent = []
        self.client = self.enterContext(TestClient(create_app(
            evidence=self.evidence, token="pilot-a,pilot-b", clock=lambda: self.time,
            database=Path(temp) / "trip.sqlite3", rider_advice=True,
            push=lambda device, rec: self.sent.append((device, rec)),
        ), headers={"Authorization": "Bearer pilot-a"}))

    def start(self):
        candidates = self.client.post("/v2/candidates", json={"origin": "Start", "destination": "End"}).json()
        result = self.client.post("/v2/trips", json={
            "candidate_set_id": candidates["candidate_set_id"], "selected_route_id": "current",
        })
        self.assertEqual(200, result.status_code, result.text)
        return result.json()

    def test_model_and_raw_are_run_with_explicit_reference_and_partial_coverage(self):
        item = self.start()
        evaluation = item["evaluation"]
        self.assertEqual("current", item["reference_id"])
        self.assertEqual("SWITCH", evaluation["advice"]["action"])
        self.assertEqual("alternative", evaluation["advice"]["route_id"])
        self.assertFalse(evaluation["comparison"]["comparison_complete"])
        self.assertIn("MISSING_TRANSFER_WALK", evaluation["route_evidence"]["unavailable-2"])
        self.assertIsNone(evaluation["estimates_seconds"]["unavailable-2"])
        self.assertFalse(evaluation["notification"]["eligible"])

    def test_switch_is_versioned_idempotent_and_expiry_is_enforced(self):
        item = self.start()
        base = "/v2/trips/" + item["trip_id"]
        rec = item["evaluation"]["recommendation_id"]
        self.assertIsNotNone(rec)
        path = f"{base}/recommendations/{rec}/actions"
        payload = {"action": "SWITCH", "route_version": 1, "idempotency_key": "test-switch"}
        result = self.client.post(path, json=payload)
        self.assertEqual(200, result.status_code, result.text)
        self.assertEqual("alternative", result.json()["reference_id"])
        self.assertEqual(2, result.json()["route_version"])
        self.assertEqual(2, self.client.post(path, json=payload).json()["route_version"])
        self.assertEqual(409, self.client.post(path, json=dict(payload, action="STAY")).status_code)
        self.assertEqual(404, self.client.get(base, headers={"Authorization": "Bearer pilot-b"}).status_code)
        self.assertEqual("STOPPED", self.client.delete(base).json()["state"])
        self.assertEqual("STOPPED", self.client.delete(base).json()["state"])

    def test_late_action_and_post_boarding_comparison_are_unavailable(self):
        item = self.start()
        base = "/v2/trips/" + item["trip_id"]
        rec = item["evaluation"]["recommendation_id"]
        self.time += 61
        result = self.client.post(f"{base}/recommendations/{rec}/actions", json={
            "action": "STAY", "route_version": 1, "idempotency_key": "late-stay",
        })
        self.assertEqual(410, result.status_code)
        self.assertEqual("UNKNOWN", self.client.get(base).json()["state"])
        boarded = self.client.post(base + "/check-ins", json={"state": "ON_TRAIN"}).json()
        self.assertEqual("ON_TRAIN", boarded["state"])
        self.assertIsNone(boarded["evaluation"])

    def test_platform_check_in_rebases_the_comparison(self):
        item = self.start()
        base = "/v2/trips/" + item["trip_id"]
        result = self.client.post(base + "/check-ins", json={
            "state": "WAITING", "platform_stop_id": item["waiting_platform"],
        })
        self.assertEqual(200, result.status_code, result.text)
        self.assertEqual("WAITING", result.json()["state"])
        self.assertEqual("SWITCH", result.json()["evaluation"]["advice"]["action"])

    def test_latest_failed_capture_is_not_replaced_by_stale_success(self):
        evidence = self.evidence
        evidence.feeds.append(dict(evidence.feeds[0], status="MISSING", fetched_at=evidence.request["decision_time"]))
        result = evaluate_app(evidence.request, static_data(), evidence.feeds, evidence.estimator)
        self.assertEqual("UNDETERMINED", result["advice"]["action"])
        for result in result["forecasts"].values():
            self.assertIsNone(next(route for route in result["routes"] if route["id"] == "current")["total_duration_seconds"])

    def test_push_requires_distinct_source_updates_and_is_reserved_once(self):
        alerts = self.evidence.feeds[-1]
        alerts["alerts"] = [alert(effect="SIGNIFICANT_DELAYS", start=-60)]
        self.client.put("/v2/device", json={"token": "0" * 64})
        item = self.start()
        self.assertTrue(item["evaluation"]["notification"]["eligible"])
        self.client.app.state.monitor_tick()
        self.client.app.state.monitor_tick()
        self.assertEqual([], self.sent)
        self.time += 10
        self.evidence.feeds[0].update(source_updated_at=stamp(5), fetched_at=stamp(8))
        self.client.app.state.monitor_tick()
        self.client.app.state.monitor_tick()
        self.assertEqual(1, len(self.sent))
        self.assertEqual(item["trip_id"], self.sent[0][1]["trip_id"])
