"""Exercise Places resolution, Routes normalization and real scoring with controlled inputs."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from algo.tests.test_baseline import NOW, snapshot, stamp, static_data, trip
from algo.tests.test_google_routes import ALIGHT_POINT, BOARD_POINT, DESTINATION_POINT, ORIGIN_POINT, route
from backend.api import create_app
from backend.feeds import LiveEvidence
from backend.places import Places


class Provider:
    routes_requests = []

    def __init__(self, **_options):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass

    def post_json(self, url, payload, headers):
        if url.endswith(":autocomplete"):
            return SimpleNamespace(body=json.dumps({"suggestions": [{"placePrediction": {
                "placeId": "synthetic-place", "structuredFormat": {
                    "mainText": {"text": "Synthetic destination"},
                    "secondaryText": {"text": "NYC"},
                },
            }}]}))
        self.routes_requests.append(payload)
        candidate = route()
        ride = candidate["legs"][0]["steps"][1]["transitDetails"]
        ride["stopDetails"]["departureStop"]["name"] = "Synthetic station 1"
        ride["stopDetails"]["arrivalStop"]["name"] = "Synthetic station 2"
        ride["stopDetails"]["departureTime"] = stamp(360)
        ride["stopDetails"]["arrivalTime"] = stamp(1450)
        return SimpleNamespace(body=json.dumps({"routes": [candidate]}), requested_at=stamp(-3),
                               fetched_at=stamp(-2), status_code=200)

    def request(self, method, url, *, headers):
        assert method == "GET" and "sessionToken=" in url
        return SimpleNamespace(body=json.dumps({
            "id": "synthetic-place", "location": DESTINATION_POINT["latLng"],
            "formattedAddress": "Synthetic destination, NYC",
        }))


class LiveJourneyTests(unittest.TestCase):
    def test_provider_to_pinned_shadow_trip_and_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            places = Places()
            places.key = "synthetic-places"
            evidence = LiveEvidence()
            evidence.key = "synthetic-routes"
            static = static_data()
            for number, point in enumerate((BOARD_POINT, ALIGHT_POINT), 1):
                for suffix in ("", "N", "S"):
                    static["stops"][f"P{number}{suffix}"].update(point["latLng"])
            feeds = [snapshot([trip(departure=360, arrival=1450)]), snapshot(feed="subway-alerts")]
            clock = [NOW]
            database = Path(folder) / "trips.sqlite3"

            def make_app():
                return create_app(places=places, evidence=evidence, token="operator,other",
                                  database=database, clock=lambda: clock[0], rider_advice=True)

            headers = {"Authorization": "Bearer operator"}
            with (patch("backend.places.HttpClient", Provider), patch("backend.feeds.HttpClient", Provider),
                  patch("backend.feeds.utc_now", return_value=stamp()), patch.object(evidence, "evidence",
                  return_value=(static, feeds)), TestClient(make_app(), headers=headers) as client):
                session = str(uuid4())
                suggestions = client.post("/v2/places/autocomplete", json={
                    "query": "Synthetic", "session": session,
                }).json()["suggestions"]
                selection = {"place_id": suggestions[0]["place_id"], "session": session}
                self.assertEqual(client.post("/v2/places/resolve", json=selection,
                    headers={"Authorization": "Bearer other"}).status_code, 409)
                destination = client.post("/v2/places/resolve", json=selection).json()
                self.assertEqual(client.post("/v2/places/resolve", json=selection).status_code, 409)
                destination.pop("attributions")
                candidates = client.post("/v2/candidates", json={
                    "origin": {"label": "Origin", **ORIGIN_POINT["latLng"]}, "destination": destination,
                }).json()
                planned = candidates["routes"][0]
                self.assertEqual(1510, planned["planned_seconds"])
                self.assertEqual({"location": DESTINATION_POINT}, Provider.routes_requests[-1]["destination"])
                # Saved commutes match the service pattern, not a stale
                # candidate ID tied to the first origin coordinates.
                moved_origin = dict(ORIGIN_POINT["latLng"])
                moved_origin["latitude"] += 0.00005
                refreshed_candidates = client.post("/v2/candidates", json={
                    "origin": {"label": "Nearby origin", **moved_origin}, "destination": destination,
                }).json()
                refreshed_route = refreshed_candidates["routes"][0]
                self.assertNotEqual(candidates["candidate_set_id"], refreshed_candidates["candidate_set_id"])
                self.assertNotEqual(planned["id"], refreshed_route["id"])
                self.assertEqual(planned["pattern_id"], refreshed_route["pattern_id"])
                start = {"candidate_set_id": candidates["candidate_set_id"], "selected_route_id": planned["id"],
                         "idempotency_key": str(uuid4())}
                created = client.post("/v2/trips", json=start).json()
                self.assertTrue(created["shadow"])
                self.assertEqual("pending", created["evaluation_status"])
                client.app.state.monitor_tick()
                url = f"/v2/trips/{created['trip_id']}"
                checked = client.get(url).json()
                self.assertEqual("evaluated", checked["evaluation_status"])
                evaluation = checked["evaluation"]
                self.assertEqual(planned["id"], evaluation["reference_id"])
                self.assertEqual(1510, evaluation["raw_estimates_seconds"][planned["id"]])
                self.assertIsNotNone(evaluation["adjusted_estimates_seconds"][planned["id"]])
                self.assertIsNone(evaluation["recommendation_id"])
                preview = client.post("/v2/trips", json=dict(start, preview=True, idempotency_key=str(uuid4())))
                self.assertTrue(preview.json()["preview"])
                self.assertEqual("AT_ORIGIN", client.get(url).json()["state"])
                self.assertEqual(409, client.post("/v2/trips", json=dict(start, preview=True)).status_code)
            clock[0] += 310
            with TestClient(make_app(), headers=headers) as restarted:
                self.assertEqual(created["trip_id"], restarted.post("/v2/trips", json=start).json()["trip_id"])
