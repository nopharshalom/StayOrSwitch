"""Exercise the consumer monitoring path with a real shared cache and controlled feeds."""
from collections import Counter
from pathlib import Path
from contextlib import closing
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from algo.tests.test_baseline import NOW, snapshot, static_data, trip
from backend.api import create_app
from backend.feeds import LiveEvidence
from backend.monitor import challengers
from backend.tests.test_trip_api import Evidence


class ContinuousTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.database = Path(folder) / "trips.sqlite3"
        self.now = NOW
        self.cache = LiveEvidence()
        self.addCleanup(self.cache.close)
        self.cache.static = static_data()
        self.cache.static_loaded_at = time.monotonic()
        self.fixture = Evidence()
        self.candidate_calls = self.enterContext(patch.object(
            self.cache, "candidates", wraps=self.fixture.candidates))
        self.fetched = Counter()
        self.blocked = Event()
        self.release = Event()
        self.enterContext(patch("backend.feeds.mta.collect_feed", side_effect=self.collect))

    def collect(self, feed, _):
        self.fetched[feed] += 1
        if feed == "bdfm" and not self.release.is_set():
            self.blocked.set()
            if not self.release.wait(5):
                raise RuntimeError("test barrier timed out")
        if feed == "g":
            return dict(snapshot(feed="g"), status="MISSING")
        return snapshot(feed=feed) if feed == "subway-alerts" else snapshot([
            trip(departure=360, arrival=1450)], feed=feed)

    def app(self):
        return TestClient(create_app(evidence=self.cache, database=self.database,
                                    clock=lambda: self.now, token="one,two,three"))

    def start(self, client, owner, key):
        headers = {"Authorization": f"Bearer {owner}"}
        candidates = client.post("/v2/candidates", headers=headers,
                                 json={"origin": "Start", "destination": "End"}).json()
        result = client.post("/v2/trips", headers=headers, json={
            "candidate_set_id": candidates["candidate_set_id"], "selected_route_id": "current",
            "idempotency_key": key, "continuous": True, "observed_at": self.now,
        })
        self.assertEqual(200, result.status_code, result.text)
        return f"/v2/trips/{result.json()['trip_id']}", headers

    def traces(self, path):
        with closing(sqlite3.connect(self.database)) as db:
            return db.execute("SELECT body FROM shadow_traces WHERE trip_id=? ORDER BY id",
                              (path.rsplit("/", 1)[1],)).fetchall()

    def test_shared_feed_restart_and_expiry(self):
        self.release.set()
        with self.app() as client:
            first, headers = self.start(client, "one", "request-one")
            second, other = self.start(client, "two", "request-two")
            client.app.state.monitor_tick()
            self.assertEqual({"bdfm": 1, "g": 1, "subway-alerts": 1}, self.fetched)
            for path, auth in ((first, headers), (second, other)):
                result = client.get(path, headers=auth).json()
                self.assertEqual("EVALUATING", result["monitoring_health"])
                self.assertEqual("current", result["reference_id"])
                self.assertIsNone(result["evaluation"]["recommendation_id"])
                self.assertTrue(result["shadow"])
                self.assertIn('"notification_challengers"', self.traces(path)[0][0])
            self.now += 10
            client.app.state.monitor_tick()
            self.assertEqual(2, len(self.traces(first)))
            self.assertEqual(2, self.candidate_calls.call_count)
            with closing(sqlite3.connect(self.database)) as db:
                self.assertEqual([], db.execute("SELECT * FROM google_usage").fetchall())
        with self.app() as restarted:
            with self.cache.feed_lock:
                self.cache.next_poll.clear()
                self.cache.snapshots.clear()
            restarted.app.state.monitor_tick()
            self.assertEqual({"bdfm": 2, "g": 2, "subway-alerts": 2}, self.fetched)
            result = restarted.get(first, headers=headers).json()
            self.assertEqual("ACTIVE", result["lifecycle"])
            self.assertEqual("ROUTE_CONTEXT_UNAVAILABLE", result["monitoring_reason"])
            self.assertIsNone(result["evaluation"])
            self.now += 51
            restarted.app.state.monitor_tick()
            result = restarted.get(second, headers=other).json()
            self.assertEqual("PAUSED", result["monitoring_health"])
            self.assertEqual("RIDER_EVIDENCE_EXPIRED", result["monitoring_reason"])
            self.assertEqual(2, self.candidate_calls.call_count)

    def test_stop_and_supersession_win_against_inflight_results(self):
        with self.app() as client:
            first, headers = self.start(client, "one", "request-one")
            second, other = self.start(client, "two", "request-two")
            client.app.state.monitor_tick(wait_for_shadow=False)
            try:
                self.assertTrue(self.blocked.wait(2))
                self.assertEqual("STOPPED", client.delete(first, headers=headers).json()["lifecycle"])
                replacement, _ = self.start(client, "two", "request-new")
                self.assertEqual("STOPPED", client.get(second, headers=other).json()["lifecycle"])
            finally:
                self.release.set()
            client.app.state.monitor_tick()
            self.assertEqual([], self.traces(first))
            self.assertEqual([], self.traces(second))
            self.assertTrue(self.traces(replacement))

    def test_new_observation_invalidates_inflight_evaluation(self):
        with self.app() as client:
            path, headers = self.start(client, "one", "request-one")
            client.app.state.monitor_tick(wait_for_shadow=False)
            try:
                self.assertTrue(self.blocked.wait(2))
                self.now += 5
                checked = client.post(path + "/check-ins", headers=headers, json={
                    "state": "WALKING", "observed_at": self.now,
                    "observation_id": "afc3fa44-e440-4684-bc8a-53dd9e26f163",
                })
                self.assertEqual(200, checked.status_code, checked.text)
                self.assertEqual(1, checked.json()["observation_revision"])
            finally:
                self.release.set()
            client.app.state.monitor_tick()
            self.assertTrue(all('"RIDER_PHASE_UNSUPPORTED"' in row[0] for row in self.traces(path)))
            result = client.get(path, headers=headers).json()
            self.assertEqual("WALKING", result["rider_phase"])
            self.assertEqual("PAUSED", result["monitoring_health"])
            self.assertIsNone(result["evaluation"])

    def test_unrelated_feed_finishes_while_train_feed_is_blocked(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as workers:
            blocked = workers.submit(self.cache.watch, ["F"])
            try:
                self.assertTrue(self.blocked.wait(2))
                other = workers.submit(self.cache.watch, ["G"]).result(timeout=2)
                self.assertEqual("MISSING", next(item for item in other if item["feed_id"] == "g")["status"])
                self.assertEqual(1, self.fetched["subway-alerts"])
            finally:
                self.release.set()
            blocked.result()


class ChallengerTests(TestCase):
    def test_challengers_vary_incident_and_savings_gates_without_bypassing_deadline(self):
        value = {"estimates_seconds": {"stay": 1200}, "reference_id": "stay",
                 "advice": {"estimated_savings_seconds": 150},
                 "notification": {"reason": "NO_RELEVANT_INCIDENT"}}
        result = challengers(value)
        self.assertTrue(result["relative_without_incident"]["eligible"])
        self.assertEqual("BELOW_THRESHOLD", result["combined_without_incident"]["reason"])
        value["advice"]["estimated_savings_seconds"] = 180
        self.assertTrue(challengers(value)["combined_without_incident"]["eligible"])
        value["notification"]["reason"] = "INSUFFICIENT_RESPONSE_TIME"
        self.assertTrue(all(not item["eligible"] for item in challengers(value).values()))
