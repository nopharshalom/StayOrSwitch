"""Candidate lookup and shared as-of evidence for the trip service."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import os
import hashlib
from pathlib import Path
from threading import Lock
import time

from data.delay_profiles import ProfileEstimator
from stayorswitch import mta
from stayorswitch.google_routes import normalize_google_response
from stayorswitch.integration import REPOSITORY, endpoint, load_static, route_ids
from stayorswitch.matching import _epoch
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
        self.usage = None
        self.key = os.environ.get("GOOGLE_ROUTES_API_KEY")
        self.cache = Path(os.getenv("STAYORSWITCH_MTA_CACHE", "data/local/mta"))
        self.estimator = ProfileEstimator(REPOSITORY / "data/artifacts/october-2026-profiles-full-train.json.gz")
        self.lock = Lock()
        self.static = None
        self.static_loaded_at = 0
        self.feed_lock = Lock()
        self.snapshots = {}
        self.inflight = {}
        self.next_poll = {}
        self.failures = {}
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="mta")
        self.lag = 30

    def candidates(self, origin, destination):
        if not self.key:
            raise RuntimeError("Provider credentials unavailable")
        # Route to the same coordinates used by normalization and native Maps.
        # A place-ID waypoint can snap independently to a different entrance.
        waypoints = [
            {key: value[key] for key in ("latitude", "longitude")}
            if isinstance(value, dict) else value
            for value in (origin, destination)
        ]
        with HttpClient(timeout_seconds=12) as client, (
            self.usage.attempt("routes") if self.usage else nullcontext()
        ):
            result = query_routes(client, self.key, *waypoints)
        return normalize_google_response(
            result["response"], queried_at=result["requested_at"], received_at=result["received_at"],
            decision_time=utc_now(), origin=contract_endpoint("origin", origin),
            destination=contract_endpoint("destination", destination),
        )

    def evidence(self, request):
        with self.lock:
            now = time.monotonic()
            if self.static is None or now - self.static_loaded_at >= 86400:
                with HttpClient(timeout_seconds=10) as client:
                    self.static, _ = load_static(self.cache, client)
                self.static_loaded_at = now
            static = self.static
        return static, self.watch(route_ids(request, static))

    def watch(self, lines):
        groups = (*mta.route_feed_ids(lines), mta.ALERTS_FEED_ID)
        with self.feed_lock:
            pending = []
            for group in groups:
                if group not in self.inflight and time.monotonic() >= self.next_poll.get(group, 0):
                    self.inflight[group] = self.pool.submit(self._poll, group)
                if group in self.inflight:
                    pending.append(self.inflight[group])
        for job in pending:
            job.result()
        with self.feed_lock:
            return [item for group in groups for item in self.snapshots.get(group, [])]

    def _poll(self, group):
        with HttpClient(timeout_seconds=5) as client:
            item = mta.collect_feed(group, client.get)
        with self.feed_lock:
            now = time.time()
            history = self.snapshots.get(group, []) if group == mta.ALERTS_FEED_ID else []
            self.snapshots[group] = [entry for entry in history
                                     if now - _epoch(entry["fetched_at"]) <= 3600] + [item]
            failures = self.failures.get(group, 0) + 1 if item.get("status") == "MISSING" else 0
            self.failures[group] = failures
            self.next_poll[group] = time.monotonic() + min(120, self.lag * 2 ** min(failures, 2))
            del self.inflight[group]

    def close(self):
        self.pool.shutdown()
