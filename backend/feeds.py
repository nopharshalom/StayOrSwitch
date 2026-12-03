"""Candidate lookup and shared as-of evidence for the trip service."""
import os
import hashlib
from pathlib import Path
from threading import Lock
import time

from data.delay_profiles import ProfileEstimator
from stayorswitch import mta
from stayorswitch.google_routes import normalize_google_response
from stayorswitch.integration import REPOSITORY, endpoint, load_static, route_ids
from stayorswitch.network import HttpClient, utc_now
from stayorswitch.provider_client import query_routes


def contract_endpoint(role, value):
    if isinstance(value, str):
        return endpoint(role, value)
    point = {key: value[key] for key in ("latitude", "longitude")}
    identity = value.get("place_id") or ",".join(f"{number:.6f}" for number in point.values())
    suffix = hashlib.sha256(identity.encode()).hexdigest()[:16]
    return {"id": f"{role}-{suffix}", "name": value["label"], "coordinates": point,
            "provider_place_id": value.get("place_id"), "mta_stop_id": None}


class LiveEvidence:
    def __init__(self):
        self.key = os.environ.get("GOOGLE_ROUTES_API_KEY")
        self.cache = Path(os.getenv("STAYORSWITCH_MTA_CACHE", "data/local/mta"))
        self.estimator = ProfileEstimator(REPOSITORY / "data/artifacts/october-2026-profiles-full-train.json.gz")
        self.lock = Lock()
        self.static = None
        self.static_loaded_at = 0
        self.snapshots = []
        self.last_poll = {}
        self.lag = 30

    def candidates(self, origin, destination):
        if not self.key:
            raise RuntimeError("Provider credentials unavailable")
        with HttpClient() as client:
            result = query_routes(client, self.key, origin, destination)
        return normalize_google_response(
            result["response"], queried_at=result["requested_at"], received_at=result["received_at"],
            decision_time=utc_now(), origin=contract_endpoint("origin", origin),
            destination=contract_endpoint("destination", destination),
        )

    def evidence(self, request):
        with self.lock, HttpClient() as client:
            now = time.monotonic()
            if self.static is None or now - self.static_loaded_at >= 86400:
                self.static, _ = load_static(self.cache, client)
                self.static_loaded_at = now
            lines = route_ids(request, self.static)
            due = [line for line in lines if any(
                now - self.last_poll.get(fid, float("-inf")) >= self.lag
                for fid in mta.route_feed_ids([line]))]
            if due or now - self.last_poll.get(mta.ALERTS_FEED_ID, float("-inf")) >= self.lag:
                fresh = mta.collect_feeds(due, client.get)
                fetched = {s["feed_id"] for s in fresh}
                self.snapshots = [
                    s for s in self.snapshots
                    if (s["feed_id"] not in fetched and s["kind"] != "alerts")
                    or (s["kind"] == "alerts" and time.time() - mta._epoch(s["fetched_at"]) <= 3600)
                ] + fresh
                self.last_poll.update({fid: now for fid in fetched})
            return self.static, list(self.snapshots)
