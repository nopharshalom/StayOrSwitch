"""Backend integration tests for Milestone 4A observation ingestion and tracker state."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from stayorswitch.matching import _iso
from algo.tests.test_baseline import NOW, request, route, snapshot, static_data, trip
from backend.api import create_app
from backend.feeds import LiveEvidence


class ObservationAndTrackerTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.database = Path(folder) / "trips.sqlite3"
        self.now = NOW
        self.cache = LiveEvidence()
        self.cache.lag = 0
        self.addCleanup(self.cache.close)
        static = static_data()
        static["stops"]["P1N"].update(latitude=40.7500, longitude=-73.9400)
        static["stops"]["P1"].update(latitude=40.7500, longitude=-73.9400)
        static["stops"]["P2N"].update(latitude=40.7660, longitude=-73.9400)
        static["stops"]["P2"].update(latitude=40.7660, longitude=-73.9400)
        static["route_patterns"] = {"F": [["P1N", "P2N"]]}
        self.cache.static = static
        self.cache.static_loaded_at = time.monotonic()

        self.blocked = Event()
        self.release = Event()
        self.release.set()
        self.request = request([route()])
        self.request["itineraries"][0]["legs"][1]["transit"]["headsign"] = "Uptown"
        self.enterContext(patch.object(self.cache, "candidates", side_effect=self.make_candidates))
        self.enterContext(patch("backend.feeds.mta.collect_feed", side_effect=self.collect))

    def make_candidates(self, *_args):
        return {"request": self.request, "issues": []}

    def collect(self, feed, _):
        if feed == "bdfm" and not self.release.is_set():
            self.blocked.set()
            if not self.release.wait(5):
                raise RuntimeError("barrier timeout")
        if feed == "subway-alerts":
            return dict(snapshot(feed="subway-alerts"), fetched_at=_iso(self.now), source_updated_at=_iso(self.now - 5))
        t1 = trip("t1", "F", departure=120, arrival=600)
        t2 = trip("t2", "F", departure=400, arrival=900)
        for item in (t1, t2):
            item["timestamp"] = self.now - 10
        return dict(snapshot([t1, t2], feed=feed), fetched_at=_iso(self.now), source_updated_at=_iso(self.now - 5))

    def app(self, token="pilot-a,pilot-b"):
        return TestClient(create_app(evidence=self.cache, database=self.database,
                                    clock=lambda: self.now, token=token))

    def start(self, client, headers, *, consent=True, preview=False):
        cands = client.post("/v2/candidates", headers=headers,
                            json={"origin": "Start", "destination": "End"}).json()
        res = client.post("/v2/trips", headers=headers, json={
            "candidate_set_id": cands["candidate_set_id"], "selected_route_id": "current",
            "idempotency_key": str(uuid4()), "continuous": not preview, "preview": preview,
            "monitoring_consent": consent, "observed_at": self.now,
        })
        return res

    def test_consent_validation_batch_ack_and_permanent_rejections(self):
        headers = {"Authorization": "Bearer pilot-a"}
        other = {"Authorization": "Bearer pilot-b"}
        with self.app() as client:
            denied = self.start(client, headers, consent=False)
            self.assertEqual(422, denied.status_code)

            preview = self.start(client, headers, consent=False, preview=True).json()
            self.assertEqual(409, client.post(f"/v2/trips/{preview['trip_id']}/observations", headers=headers, json={
                "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                                  "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.75, "longitude": -73.94}],
            }).status_code)

            active = self.start(client, headers, consent=True).json()
            tid = active["trip_id"]
            self.assertEqual(404, client.post(f"/v2/trips/{tid}/observations", headers=other, json={
                "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                                  "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.75, "longitude": -73.94}],
            }).status_code)
            self.assertEqual(413, client.post(f"/v2/trips/{tid}/observations", headers=headers,
                                              content=b"{" + b" " * 66000 + b"}").status_code)
            self.assertEqual(400, client.post(f"/v2/trips/{tid}/observations", headers=headers,
                                              content=b"not-json").status_code)
            self.assertEqual(422, client.post(f"/v2/trips/{tid}/observations", headers=headers, json={
                "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                                  "source": "IOS_BACKGROUND_LOCATION", "latitude": 999.0, "longitude": -73.94}],
            }).status_code)

            ev_ok = str(uuid4())
            ev_bad_ver = str(uuid4())
            ev_missing_coords = str(uuid4())
            ev_future = str(uuid4())
            batch = [
                {"event_id": ev_ok, "route_version": 1, "observed_at": self.now + 5,
                 "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7500, "longitude": -73.9400,
                 "horizontal_accuracy_meters": 20.0},
                {"event_id": ev_ok, "route_version": 1, "observed_at": self.now + 5,
                 "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7500, "longitude": -73.9400,
                 "horizontal_accuracy_meters": 20.0},
                {"event_id": ev_bad_ver, "route_version": 2, "observed_at": self.now + 5,
                 "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7500, "longitude": -73.9400},
                {"event_id": ev_missing_coords, "route_version": 1, "observed_at": self.now + 5,
                 "source": "IOS_BACKGROUND_LOCATION"},
                {"event_id": ev_future, "route_version": 1, "observed_at": self.now + 500,
                 "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7500, "longitude": -73.9400},
            ]
            ack = client.post(f"/v2/trips/{tid}/observations", headers=headers, json={"observations": batch})
            self.assertEqual(200, ack.status_code, ack.text)
            body = ack.json()
            self.assertEqual([ev_ok], body["accepted"])
            self.assertEqual([ev_ok], body["duplicates"])
            reasons = {item["event_id"]: item["reason"] for item in body["rejected"]}
            self.assertEqual({
                ev_bad_ver: "ROUTE_VERSION_MISMATCH",
                ev_missing_coords: "MISSING_COORDINATES",
                ev_future: "INVALID_OBSERVATION_TIME",
            }, reasons)
            self.assertEqual(1, body["observation_revision"])

            # Conflicting payload on same event_id -> permanent rejection.
            conflict = client.post(f"/v2/trips/{tid}/observations", headers=headers, json={
                "observations": [{"event_id": ev_ok, "route_version": 1, "observed_at": self.now + 5,
                                  "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7660, "longitude": -73.9400}],
            }).json()
            self.assertEqual("CONFLICTING_DUPLICATE_EVENT", conflict["rejected"][0]["reason"])
            self.assertTrue(conflict["rejected"][0]["permanent"])

    def test_tracker_progression_revocation_restart_and_stop_purge(self):
        headers = {"Authorization": "Bearer pilot-a"}
        with self.app() as client:
            active = self.start(client, headers, consent=True).json()
            tid = active["trip_id"]
            client.app.state.monitor_tick()

            # Station proximity -> NEAR_STATION (NOT WAITING).
            self.now += 30
            client.post(f"/v2/trips/{tid}/observations", headers=headers, json={
                "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                                  "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7500, "longitude": -73.9400,
                                  "horizontal_accuracy_meters": 15.0}],
            })
            client.app.state.monitor_tick()
            state1 = client.get(f"/v2/trips/{tid}", headers=headers).json()
            self.assertEqual("NEAR_STATION", state1["rider_phase"])
            self.assertEqual("POSSIBLY_INSIDE_STATION", state1["physical_state"])
            self.assertIsNone(state1["evaluation"])

            # Cross departure window -> BOARDING_UNCERTAIN + optional confirmation_prompt.
            self.now += 150
            client.app.state.monitor_tick()
            state2 = client.get(f"/v2/trips/{tid}", headers=headers).json()
            self.assertEqual("BOARDING_UNCERTAIN", state2["rider_phase"])
            self.assertIsNone(state2["confirmation_prompt"])
            self.assertEqual("RIDER_EVIDENCE_EXPIRED", state2["monitoring_reason"])

            # Decline prompt once -> no longer re-prompted.
            client.post(f"/v2/trips/{tid}/observations", headers=headers, json={
                "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                                  "source": "RIDER_CONFIRMATION", "confirmation_declined": True}],
            })
            state3 = client.get(f"/v2/trips/{tid}", headers=headers).json()
            self.assertIsNone(state3["confirmation_prompt"])

            # Verify no raw GPS coordinates leaked into shadow_traces and zero Google calls occurred.
            with closing(sqlite3.connect(self.database)) as db:
                traces = db.execute("SELECT body FROM shadow_traces WHERE trip_id=?", (tid,)).fetchall()
                self.assertTrue(traces)
                import json
                research = [json.loads(row)["remaining_journey"] for (row,) in traces
                            if "remaining_journey" in json.loads(row)]
                self.assertTrue(research)
                self.assertTrue(all(not policy["eligible"] for row in research for policy in row["policies"].values()))
                self.assertTrue(any("PHYSICAL_OCCUPANCY_UNESTABLISHED" in row["assessment"]["reasons"]
                                    for row in research))
                for (row,) in traces:
                    self.assertNotIn("40.75", row)
                    self.assertNotIn("-73.94", row)
                self.assertEqual([], db.execute("SELECT * FROM google_usage").fetchall())

        # Backend restart preserves checkpoint and inferred_state while ROUTE_CONTEXT_UNAVAILABLE.
        with self.app() as restarted:
            restarted.app.state.monitor_tick()
            restored = restarted.get(f"/v2/trips/{tid}", headers=headers).json()
            self.assertEqual("ACTIVE", restored["lifecycle"])
            self.assertIsNotNone(restored["inferred_state"])
            self.assertIsNone(restored["evaluation"])
            self.assertEqual("PAUSED", restored["monitoring_health"])
            self.assertEqual("RIDER_EVIDENCE_EXPIRED", restored["monitoring_reason"])
            self.assertIn("HISTORICAL_SNAPSHOTS_UNAVAILABLE", restored["inferred_state"]["abstention_reasons"])

            # Permission revocation -> RIDER_PERMISSION_REVOKED; delayed obs cannot override it.
            self.now += 20
            restarted.post(f"/v2/trips/{tid}/observations", headers=headers, json={
                "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                                  "source": "PERMISSION_STATUS", "permission_revoked": True}],
            })
            self.now += 10
            late = restarted.post(f"/v2/trips/{tid}/observations", headers=headers, json={
                "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now - 25,
                                  "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7660, "longitude": -73.9400}],
            })
            self.assertEqual(410, late.status_code)
            with closing(sqlite3.connect(self.database)) as db:
                self.assertEqual([("PERMISSION_STATUS",)], db.execute(
                    "SELECT source FROM trip_observations WHERE trip_id=?", (tid,)).fetchall())
            restarted.app.state.monitor_tick()
            revoked = restarted.get(f"/v2/trips/{tid}", headers=headers).json()
            self.assertEqual("RIDER_PERMISSION_REVOKED", revoked["monitoring_reason"])
            self.assertEqual("UNKNOWN", revoked["rider_phase"])

            # Stop deletes trip_observations immediately; further uploads return 410 TRIP_ENDED.
            stopped = restarted.delete(f"/v2/trips/{tid}", headers=headers).json()
            self.assertEqual("STOPPED", stopped["lifecycle"])
            self.assertEqual(410, restarted.post(f"/v2/trips/{tid}/observations", headers=headers, json={
                "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                                  "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7660, "longitude": -73.9400}],
            }).status_code)
            with closing(sqlite3.connect(self.database)) as db:
                self.assertEqual([], db.execute("SELECT * FROM trip_observations WHERE trip_id=?", (tid,)).fetchall())

    def test_concurrent_observation_fences_inflight_shadow_commit(self):
        headers = {"Authorization": "Bearer pilot-a"}
        self.release.clear()
        with self.app() as client:
            active = self.start(client, headers, consent=True).json()
            tid = active["trip_id"]
            client.app.state.monitor_tick(wait_for_shadow=False)
            try:
                self.assertTrue(self.blocked.wait(2))
                self.now += 5
                ack = client.post(f"/v2/trips/{tid}/observations", headers=headers, json={
                    "observations": [{"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                                      "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.7500, "longitude": -73.9400,
                                      "horizontal_accuracy_meters": 20.0}],
                })
                self.assertEqual(200, ack.status_code)
                self.assertEqual(1, ack.json()["observation_revision"])
            finally:
                self.release.set()
            client.app.state.monitor_tick()
            res = client.get(f"/v2/trips/{tid}", headers=headers).json()
            self.assertEqual(1, res["observation_revision"])


    def test_remaining_shadow_commit_expires_and_never_reserves_push(self):
        import json
        from unittest.mock import Mock
        from cryptography.fernet import Fernet
        from backend.monitor import evaluate_shadow

        headers = {"Authorization": "Bearer pilot-a"}
        push = Mock()
        with TestClient(create_app(evidence=self.cache, database=self.database,
                                   clock=lambda: self.now, token="pilot-a", rider_advice=True,
                                   push=push, controlled_cipher=Fernet(Fernet.generate_key()))) as client:
            tid = self.start(client, headers, consent=True).json()["trip_id"]
            client.app.state.monitor_tick()
            result_cutoff = self.now
            policy = dict(path="via-4", deadline=result_cutoff + 5, eligible=False)
            result = dict(cutoff=result_cutoff, schema_version="remaining-journey-v1",
                          evidence_class="synthetic", policies={"relative_timing": policy})

            def work(trip, clock, evidence, refresh, observations=()):
                reason, feeds = evaluate_shadow(trip, clock, evidence, refresh, observations)
                trip["remaining_work"] = result, "source-2"
                self.now = policy["deadline"]
                return reason, feeds

            with patch("backend.api.evaluate_shadow", side_effect=work):
                client.app.state.monitor_tick()

            with closing(sqlite3.connect(self.database)) as db:
                trace = json.loads(db.execute("SELECT body FROM shadow_traces WHERE trip_id=? ORDER BY id DESC",
                                               (tid,)).fetchone()[0])["remaining_journey"]
                self.assertEqual(policy["deadline"], trace["commit_cutoff"])
                self.assertEqual(result_cutoff, trace["cutoff"])
                self.assertFalse(trace["policies"]["relative_timing"]["eligible"])
                self.assertEqual("DEADLINE_EXPIRED_DURING_STABILITY", trace["policies"]["relative_timing"]["reason"])
                self.assertEqual([], db.execute("SELECT * FROM push_outbox").fetchall())
                self.assertEqual([], db.execute("SELECT * FROM controlled_outbox").fetchall())
                self.assertEqual([], db.execute("SELECT * FROM google_usage").fetchall())
            push.assert_not_called()

    def test_auth_revocation_expiry_and_stream_limit(self):
        headers = {"Authorization": "Bearer pilot-a"}
        with self.app() as client:
            active = self.start(client, headers).json()
            url = f"/v2/trips/{active['trip_id']}"
            event = {"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                     "source": "IOS_BACKGROUND_LOCATION", "latitude": 40.75,
                     "longitude": -73.94, "horizontal_accuracy_meters": 12}
            streamed = client.post(url + "/observations", headers=headers,
                                   content=iter((b" " * 32000, b" " * 34000)))
            self.assertEqual(413, streamed.status_code)
            self.assertEqual(0, client.get(url, headers=headers).json()["observation_revision"])
            self.assertEqual([event["event_id"]], client.post(url + "/observations", headers=headers,
                             json={"observations": [event]}).json()["accepted"])

        with self.app(token="pilot-b") as restarted:
            self.assertEqual(401, restarted.get(url, headers=headers).status_code)
            self.assertEqual(401, restarted.post(url + "/observations", headers=headers,
                                                 json={"observations": [event]}).status_code)
            self.now += 7210
            restarted.app.state.monitor_tick()
            with closing(sqlite3.connect(self.database)) as db:
                self.assertEqual(0, db.execute("SELECT count(*) FROM trip_observations").fetchone()[0])

    def test_observation_transaction_failure_does_not_advance_api_revision(self):
        from backend.store import Store

        headers = {"Authorization": "Bearer pilot-a"}
        with self.app() as client:
            active = self.start(client, headers).json()
            url = f"/v2/trips/{active['trip_id']}"
            event = {"event_id": str(uuid4()), "route_version": 1, "observed_at": self.now,
                     "source": "RIDER_CONFIRMATION", "reported_line": "F"}
            # Raise after INSERT but before the revision write.
            with patch.object(Store, "_write", side_effect=sqlite3.OperationalError):
                with self.assertRaises(sqlite3.OperationalError):
                    client.post(url + "/observations", headers=headers, json={"observations": [event]})
            self.assertEqual(0, client.get(url, headers=headers).json()["observation_revision"])
            ack = client.post(url + "/observations", headers=headers, json={"observations": [event]}).json()
            self.assertEqual([event["event_id"]], ack["accepted"])
            self.assertEqual(1, ack["observation_revision"])
