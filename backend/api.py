"""Local and staging HTTP interface. Live dependencies can be injected for tests."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import asynccontextmanager
from copy import deepcopy
import hashlib
import hmac
import json
import logging
import math

import httpx
import os
from threading import Event, Thread
import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError
from jsonschema import ValidationError

from stayorswitch.app_evaluation import evaluate_app
from stayorswitch.baseline import evaluate_integration
from stayorswitch.integration import integrate_supplied, route_ids
from stayorswitch.rider_tracker import TRACKER_SCHEMA_VERSION
from stayorswitch.matching import _epoch, _iso
from stayorswitch.network import NetworkError

from .controlled_notifications import Choice, Controlled, RecommendationView, Registration, SessionInput, SessionView
from .contracts import Candidates, ObservationAck, ObservationRejected, Place, PlacesMatches, TripState
from .places import Places
from .monitor import evaluate_shadow, pause_reason, trace_for
from stayorswitch.remaining_journey import finalize_shadow
from .decisions import present
from .feeds import LiveEvidence
from .store import Store
from .usage import GoogleUsage, ProviderQuotaExceeded


logger = logging.getLogger(__name__)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Endpoint(Input):
    label: str = Field(min_length=1, max_length=300)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    place_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,250}$")


class CandidateQuery(Input):
    origin: str | Endpoint
    destination: str | Endpoint


class SearchPlaces(Input):
    query: str = Field(min_length=2, max_length=160)
    session: UUID


class ResolvePlace(Input):
    place_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,250}$")
    session: UUID | None = None


class StartTrip(Input):
    candidate_set_id: str
    selected_route_id: str
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=100)
    preview: bool = False
    state: Literal["AT_ORIGIN"] = "AT_ORIGIN"
    monitor_minutes: int = Field(default=20, ge=1, le=20)
    continuous: bool = False
    monitoring_consent: bool | None = None
    observed_at: float | None = Field(default=None, allow_inf_nan=False)


class CheckIn(Input):
    state: Literal["AT_ORIGIN", "WALKING", "WAITING", "ON_TRAIN", "UNKNOWN", "COMPLETED"]
    platform_stop_id: str | None = None
    observed_at: float | None = Field(default=None, allow_inf_nan=False)
    observation_id: UUID | None = None


class ObservationEvent(Input):
    event_id: UUID
    route_version: int = Field(ge=1)
    observed_at: float = Field(ge=0, allow_inf_nan=False)
    recorded_at: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    source: Literal[
        "IOS_BACKGROUND_LOCATION", "IOS_FOREGROUND_LOCATION",
        "RIDER_CONFIRMATION", "PERMISSION_STATUS", "LEGACY_CHECKIN",
    ]
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    horizontal_accuracy_meters: float | None = Field(default=None, ge=0, le=50000, allow_inf_nan=False)
    speed_meters_per_second: float | None = Field(default=None, ge=0, le=150, allow_inf_nan=False)
    course_degrees: float | None = Field(default=None, ge=0, le=360, allow_inf_nan=False)
    reduced_accuracy: bool = False
    permission_revoked: bool = False
    buffer_overflow: bool = False
    station_stop_id: str | None = Field(default=None, max_length=64)
    platform_stop_id: str | None = Field(default=None, max_length=64)
    reported_line: str | None = Field(default=None, max_length=16)
    reported_direction: Literal["N", "S"] | None = None
    confirmation_declined: bool = False


class ObservationBatch(Input):
    observations: list[ObservationEvent] = Field(min_length=1, max_length=100)


MAX_OBSERVATION_REQUEST_BYTES = 65_536


class Action(Input):
    action: Literal["STAY", "SWITCH", "DISMISS"]
    route_version: int
    idempotency_key: str = Field(min_length=8, max_length=100)


def create_app(*, places=None, evidence=None, token=None, database=None, clock=time.time,
               push=None, rider_advice=False, controlled_cipher=None, controlled_environment="development",
               controlled_topic="com.stayorswitch.app", controlled_fake=True):
    trips, sets, device_tokens, calls = {}, {}, {}, {}
    stop = Event()
    tokens = [item.strip() for item in (token or os.getenv("STAYORSWITCH_TOKENS", "")).split(",") if item.strip()]
    jobs = {}
    executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="shadow-trip")
    own_evidence = evidence is None
    store = Store(database or os.getenv("STAYORSWITCH_DB", "backend/local/trips.sqlite3"))
    controlled = Controlled(store, controlled_cipher, clock=clock, environment=controlled_environment,
                            topic=controlled_topic, fake=controlled_fake)
    if controlled_cipher is None:
        controlled.disarm()

    usage = GoogleUsage(store, clock)
    evidence = evidence or LiveEvidence()
    places = places or Places()
    if isinstance(evidence, LiveEvidence):
        evidence.usage = usage
    if isinstance(places, Places):
        places.usage = usage
    place_sessions = {}
    place_calls = {}

    for restored in store.restore(clock()):
        if (restored.get("tracker_checkpoint") or {}).get("schema_version") != TRACKER_SCHEMA_VERSION:
            restored.update(tracker_checkpoint=None, inferred_state=None, physical_state=None)
        restored.update(request=None, evaluation=None, pending=False, history_lost=True,
                        monitor_reason="ROUTE_CONTEXT_UNAVAILABLE")
        trips[restored["id"]] = restored

    def refresh(trip):
        now = clock()
        if now >= trip["expires"]:
            trip["state"] = "EXPIRED" if trip["state"] not in {"STOPPED", "COMPLETED"} else trip["state"]
        if trip["state"] not in {"AT_ORIGIN", "WAITING"} or now >= trip["state_expires"]:
            trip["evaluation"] = None
            return
        if now >= trip["evidence_expires"]:
            trip["evaluation"] = None
            return
        request = deepcopy(trip["request"])
        if trip["state"] == "WAITING":
            request["origin"]["mta_stop_id"] = trip["platform"]
            for route in request["itineraries"]:
                first = next((i for i, leg in enumerate(route["legs"]) if leg["mode"] == "SUBWAY"), None)
                if first is None or trip["platforms"].get(route["id"]) != trip["platform"]:
                    continue
                route["legs"][first]["from"]["mta_stop_id"] = trip["platform"]
                for leg in route["legs"][:first]:
                    leg["provider_duration_seconds"] = 0
            request["itineraries"] = [
                route for route in request["itineraries"]
                if next((leg["from"].get("mta_stop_id") for leg in route["legs"]
                         if leg["mode"] == "SUBWAY"), None) == trip["platform"]
            ]
        static, snapshots = evidence.evidence(request)
        now = clock()
        if now >= min(trip["expires"], trip["state_expires"], trip["evidence_expires"]):
            trip["evaluation"] = None
            return
        request["decision_time"] = _iso(now)
        request["current_itinerary_id"] = trip["reference_id"]
        ids = {route["id"] for route in request["itineraries"]}
        unresolved = trip["unresolved"] + [
            (route["id"], ["PLATFORM_ACCESS_UNVERIFIED"]) for route in trip["request"]["itineraries"]
            if route["id"] not in ids
        ]
        result = evaluate_app(request, static, snapshots, evidence.estimator, unavailable=unresolved)
        if trip.get("continuous"):
            trip["monitor_feeds"] = result["matching"]["feed_status"]
        # Use unfiltered first-leg raw departures where known, because a rider
        # might board a train screened out by the conservative model.
        if trip["state"] == "WAITING" or trip.get("continuous"):
            for route in result["matching"]["itineraries"]:
                if route["id"] != trip["reference_id"]:
                    continue
                first = next((leg for leg in route["legs"] if leg["mode"] == "SUBWAY"), {})
                departures = [_epoch(item["departure_at"]) for item in first.get("candidates", [])
                              if _epoch(item["departure_at"]) >= trip.get("observed_at", now)]
                if departures:
                    trip["state_expires"] = min(trip["state_expires"], min(departures))
        if trip.get("continuous"):
            matched = {
                template["id"]: [
                    {"feed_id": leg["feed_id"], "line": leg["route_id"],
                     "from_stop_id": leg["from_stop_id"], "to_stop_id": leg["to_stop_id"]}
                    for leg in template["legs"]
                ]
                for template in result["matched_templates"]
            }
            trip["directional_segments"] = matched or trip.get("directional_segments", {})
        for forecast in result["forecasts"]["mta"]["routes"]:
            first = next(iter(forecast.get("selected_legs", [])), None)
            if first:
                trip["platforms"][forecast["id"]] = first["from_stop_id"]
        current = present(result, trip)
        prior = trip.get("evaluation")
        if (rider_advice and not trip.get("preview") and not trip.get("shadow_only") and current["advice"]["action"] == "SWITCH" and current["instructions"]
                and all(leg["direction"] for leg in current["instructions"])
                and _epoch(current["expires_at"]) > now):
            same = (prior and prior["advice"]["route_id"] == current["advice"]["route_id"]
                    and prior["event_family"] == current["event_family"]
                    and prior["route_version"] == current["route_version"]
                    and _epoch(prior["expires_at"]) > now)
            current["recommendation_id"] = prior["recommendation_id"] if same else uuid4().hex
        if (not prior or prior["advice"]["action"] != current["advice"]["action"]
                or prior["notification"] != current["notification"]):
            logger.info("evaluation action=%s basis=%s notification=%s shadow=%s",
                        current["advice"]["action"], current["advice"]["basis"],
                        current["notification"]["reason"], not rider_advice or trip.get("shadow_only", False))
        trip["evaluation"] = current

    def maybe_push(trip):
        value = trip.get("evaluation")
        if not rider_advice or push is None or not value or not value["notification"]["eligible"]:
            trip["confirmation"] = None
            return
        family, now = value["event_family"], clock()
        device = device_tokens.get(trip["owner"])
        if not device or family in trip["suppressed"] or now - trip["last_sent"] < 600:
            return
        signature = tuple(sorted((item["feed_id"], item["source_updated_at"] or "")
                                 for item in value["feed_status"]))
        key = (family, value["advice"]["route_id"], trip["version"])
        previous = trip.get("confirmation")
        trip["confirmation"] = (key, signature)
        if previous is None or previous[0] != key or previous[1] == signature:
            return
        if now >= _epoch(value["expires_at"]) or not value["recommendation_id"]:
            return
        # Reserve the send before delivery. Prefer a missed alert to duplicates
        # when an HTTP timeout leaves APNs acceptance unknown.
        trip["suppressed"].append(family)
        trip["last_sent"] = now
        store.save(trip, reservation=(trip["id"], family, value["recommendation_id"],
                                      _epoch(value["expires_at"])))
        return trip["id"], trip["owner"], family, device, value

    def send_reserved(reservation):
        trip_id, owner_id, family, device, value = reservation
        status = "ACCEPTED"
        try:
            if push(device, value) is False:
                status = "TOKEN_REJECTED"
        except (httpx.HTTPError, OSError, RuntimeError):
            status = "UNCONFIRMED"
            logger.warning("APNs dispatch was not confirmed")
        with store.lock:
            if status == "TOKEN_REJECTED" and device_tokens.get(owner_id) == device:
                device_tokens.pop(owner_id, None)
            store.finish_push(trip_id, family, status)

    def run_shadow(snapshot, observations):
        try:
            reason, feeds = evaluate_shadow(snapshot, clock, evidence, refresh, observations=observations)
        except (NetworkError, OSError, ValueError, RuntimeError):
            reason, feeds = "EVIDENCE_UNAVAILABLE", []
            snapshot["evaluation"] = None
        with store.lock:
            current = trips.get(snapshot["id"])
            cutoff = clock()
            if current is None or current["revision"] != snapshot["revision"] or (
                    current["version"] != snapshot["version"] or current["expires"] <= cutoff
                    or current["state"] in {"STOPPED", "COMPLETED", "EXPIRED"}):
                return
            current.update(platforms=snapshot["platforms"], state_expires=snapshot["state_expires"])
            if segments := snapshot.get("directional_segments"):
                current["directional_segments"] = segments
            if snapshot.get("inferred_state"):
                current["inferred_state"] = snapshot["inferred_state"]
                current["tracker_checkpoint"] = snapshot.get("tracker_checkpoint")
                current["physical_state"] = snapshot.get("physical_state")
                if not current.get("permission_revoked"):
                    current["state"] = snapshot["state"]
            expired = pause_reason(current, cutoff)
            snapshot["evaluation"] = None if expired else snapshot.get("evaluation")
            reason = expired or reason
            key, trace = trace_for(snapshot, reason, feeds, cutoff)
            remaining = snapshot.get("remaining_work")
            if remaining and current.get("monitoring_consent") and not current.get("permission_revoked"):
                result, source = remaining
                prior = current.get("remaining_tracking", {})
                if prior.get("route_version") != current["version"]:
                    prior = {}
                trace["remaining_journey"], tracking = finalize_shadow(result, cutoff, source, prior)
                trace["remaining_journey"]["policy_replay"] = {"source": source, "prior": prior}
                current["remaining_tracking"] = dict(tracking, route_version=current["version"])
            elif current.get("remaining_tracking"):
                current["remaining_tracking"] = {
                    key: value for key, value in current["remaining_tracking"].items()
                    if key in {"last_dispatch", "route_version", "dispatched_paths"}
                }
            if "remaining_journey" not in trace and key == current.get("last_trace_key"):
                trace = None
            current.update(monitor_reason=reason, evaluation=snapshot.get("evaluation"),
                           last_trace_key=key, pending=False)
            store.save_shadow(current, cutoff, trace)

    def tick(*, wait_for_shadow=True):
        with store.lock:
            identifiers = list(trips)
            for identifier, job in list(jobs.items()):
                if job.done():
                    jobs.pop(identifier)
                    if job.exception():
                        logger.error("Shadow evaluation failed type=%s", type(job.exception()).__name__)
            for identifier, trip in trips.items():
                if trip.get("continuous") and identifier not in jobs and clock() < trip["expires"]:
                    observations = store.load_observations(identifier)
                    jobs[identifier] = executor.submit(run_shadow, deepcopy(trip), observations)
            shadow_jobs = list(jobs.values())
            store.purge(clock())
            for identifier, candidate in list(sets.items()):
                if clock() >= candidate["expires"]:
                    sets.pop(identifier, None)
        for identifier in identifiers:
            with store.lock:
                trip = trips.get(identifier)
                if not trip:
                    continue
                if clock() >= trip["expires"]:
                    if trip["state"] not in {"STOPPED", "COMPLETED"}:
                        trip["state"] = "EXPIRED"
                    trip.update(tracker_checkpoint=None, inferred_state=None)
                    store.save_ended(trip)
                    trips.pop(identifier, None)
                    continue
                if trip.get("continuous") or (trip.get("shadow_only") and not trip.get("pending")):
                    continue
                snapshot = deepcopy(trip)
            try:
                refresh(snapshot)
            except (NetworkError, OSError, ValueError, RuntimeError) as error:
                logger.warning("Legacy evaluation failed type=%s", type(error).__name__)
                snapshot.update(evaluation=None, confirmation=None)
            with store.lock:
                current = trips.get(identifier)
                fields = ("state", "version", "expires", "revision")
                if current is None or any(current.get(key) != snapshot.get(key) for key in fields):
                    continue
                current.update(evaluation=snapshot["evaluation"], pending=False,
                               platforms=snapshot["platforms"], state_expires=snapshot["state_expires"])
                reservation = maybe_push(current) if not current.get("shadow_only") else None
            if reservation:
                send_reserved(reservation)

        if wait_for_shadow:
            wait(shadow_jobs)

    def worker():
        while not stop.wait(10):
            tick(wait_for_shadow=False)

    @asynccontextmanager
    async def lifespan(_):
        stop.clear()
        thread = Thread(target=worker, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
            executor.shutdown()
            if own_evidence:
                evidence.close()
            store.close()

    app = FastAPI(title="StayOrSwitch", version="2.0", lifespan=lifespan)
    app.state.monitor_tick = tick

    @app.middleware("http")
    async def request_id(request, call_next):
        response = await call_next(request)
        response.headers["X-Request-ID"] = uuid4().hex
        return response

    @app.exception_handler(ProviderQuotaExceeded)
    async def provider_limit(_, _exc):
        return JSONResponse({"detail": "GOOGLE_DAILY_QUOTA"}, status_code=429)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_, exc):
        errors = exc.errors()
        status = 400 if any(item["type"] == "json_invalid" for item in errors) else 422
        return JSONResponse({"detail": "INVALID_REQUEST"}, status_code=status)

    def owner(authorization):
        supplied = authorization.removeprefix("Bearer ") if authorization else ""
        if not authorization or not authorization.startswith("Bearer ") or not any(
                hmac.compare_digest(supplied.encode(), token.encode()) for token in tokens):
            raise HTTPException(401, "CREDENTIAL_REQUIRED")
        return hashlib.sha256(supplied.encode()).hexdigest()

    def load(identifier, account):
        trip = trips.get(identifier)
        if trip and trip["owner"] == account:
            return trip
        persisted = store.get(identifier, account)
        if persisted:
            return dict(persisted, evaluation=None, request=None)
        raise HTTPException(404, "TRIP_NOT_FOUND")

    def _confirmation_prompt(trip, inferred):
        if (not trip.get("continuous") or trip.get("confirmation_dismissed")
                or trip.get("permission_revoked")):
            return None
        if (not inferred or inferred["rider_phase"] not in {"BOARDING_UNCERTAIN", "POSSIBLY_RIDING"}
                or inferred["physical_occupancy_established"]
                or inferred["boarding_evidence"] == "RIDER_BOARDED_CONFIRMATION"):
            return None
        intended = [item for item in inferred.get("plausible_trains", []) if item.get("on_intended_route")]
        choices = {(item["line"], item.get("direction")) for item in intended}
        if len(choices) != 1:
            return None
        line, direction = next(iter(choices))
        dir_label = "Northbound" if direction == "N" else "Southbound" if direction == "S" else ""
        prefix = f"{dir_label} " if dir_label else ""
        return {"leg_index": 0, "line": line, "direction": direction,
                "label": f"Boarded the {prefix}{line} train?"}

    def state(trip):
        status = trip["state"]
        if status not in {"STOPPED", "COMPLETED"}:
            if clock() >= trip["expires"]:
                status = "EXPIRED"
            elif status in {"AT_ORIGIN", "WAITING"} and clock() >= trip["state_expires"]:
                status = "UNKNOWN"
        reason = None
        lifecycle = status if status in {"STOPPED", "EXPIRED", "COMPLETED"} else "ACTIVE"
        health = None
        if trip.get("continuous"):
            reason = pause_reason(trip, clock()) or trip.get("monitor_reason", "AWAITING_EVALUATION")
            if lifecycle != "ACTIVE":
                reason = "TRIP_ENDED"
            health = ("ENDED" if lifecycle != "ACTIVE" else
                      "EVALUATING" if reason in {"AWAITING_EVALUATION", "EVALUATED"} else
                      "PAUSED" if reason in {
                          "RIDER_EVIDENCE_EXPIRED", "RIDER_PHASE_UNSUPPORTED",
                          "ON_TRAIN_SHADOW_RESEARCH", "RIDER_PERMISSION_REVOKED",
                      } else "DEGRADED")
        inferred = trip.get("inferred_state")
        if (lifecycle != "ACTIVE" or trip.get("permission_revoked") or not inferred
                or inferred["observation_revision"] != trip.get("revision")):
            inferred = None
        elif inferred.get("rider_evidence_expires_at") and clock() >= _epoch(inferred["rider_evidence_expires_at"]):
            if status not in {"DIVERGED", "UNKNOWN"}:
                status = "BOARDING_UNCERTAIN" if inferred["plausible_trains"] else "UNKNOWN"
            physical = "BOARDING_UNCERTAIN" if status == "BOARDING_UNCERTAIN" else "UNKNOWN_OR_DIVERGED"
            inferred = dict(inferred, rider_phase=status, physical_occupancy_established=False,
                            confirmed_train_id=None, occupancy_confidence="AMBIGUOUS",
                            physical_state=physical, evidence_quality="DEGRADED",
                            unknown_plausible=True, stations_reachable_by_all=[],
                            abstention_reasons=sorted(set(inferred["abstention_reasons"]) | {"RIDER_EVIDENCE_EXPIRED"}))
        return {"lifecycle": lifecycle, "rider_phase": status if lifecycle == "ACTIVE" else None,
                "physical_state": (inferred["physical_state"] if inferred else trip.get("physical_state"))
                if lifecycle == "ACTIVE" else "ENDED",
                "monitoring_health": health, "monitoring_reason": reason,
                "observation_revision": trip.get("revision"),
                "monitoring_consent": trip.get("monitoring_consent"),
                "inferred_state": inferred,
                "confirmation_prompt": _confirmation_prompt(trip, inferred) if inferred and "RIDER_EVIDENCE_EXPIRED" not in inferred["abstention_reasons"] else None,
                "trip_id": trip["id"], "reference_id": trip["reference_id"],
                "route_version": trip["version"], "state": status,
                "waiting_platform": trip.get("platforms", {}).get(trip["reference_id"]),
                "shadow": not rider_advice or trip.get("preview", False) or trip.get("shadow_only", False),
                "preview": trip.get("preview", False),
                "evaluation_status": ("evaluated" if trip.get("evaluation") and status in {"AT_ORIGIN", "WAITING"}
                                      else "pending" if trip.get("pending") and status == "AT_ORIGIN" else "unavailable"),
                "expires_at": _iso(trip["expires"]), "user_action": trip.get("action"),
                "evaluation": trip.get("evaluation") if status in {"AT_ORIGIN", "WAITING"} else None}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/v2/session")
    def session(authorization: str | None = Header(None),
                x_stayorswitch_client: str | None = Header(None)):
        owner(authorization)
        if x_stayorswitch_client == "mobile":
            logger.info("Mobile pilot authenticated")
        return {"status": "ok"}

    @app.post("/v1/evaluate")
    async def v1(request: Request, authorization: str | None = Header(None)):
        owner(authorization)
        try:
            payload = await request.json()
        except ValueError:
            raise HTTPException(400, "INVALID_JSON") from None
        try:
            return evaluate_integration(integrate_supplied(payload, evidence.cache))["response"]
        except (ValueError, ValidationError, KeyError, TypeError) as exc:
            if "No verified static" in str(exc):
                raise HTTPException(503, "FEED_UNAVAILABLE") from None
            raise HTTPException(422, "INVALID_EVALUATION") from None

    def limit_places(account, operation, minute, day):
        now = clock()
        with store.lock:
            key = (account, operation)
            recent = [stamp for stamp in place_calls.get(key, []) if now - stamp < 86400]
            if len(recent) >= day or sum(now - stamp < 60 for stamp in recent) >= minute:
                raise HTTPException(429, "PLACES_QUOTA")
            place_calls[key] = recent + [now]

    @app.post("/v2/places/autocomplete", response_model=PlacesMatches)
    def autocomplete(body: SearchPlaces, authorization: str | None = Header(None)):
        account = owner(authorization)
        token = str(body.session)
        limit_places(account, "autocomplete", 30, 200)
        with store.lock:
            now = clock()
            for key, item in list(place_sessions.items()):
                if now >= item["expires"]:
                    del place_sessions[key]
            session = place_sessions.setdefault(token, {
                "owner": account, "expires": now + 300, "ids": set(), "closed": False,
            })
            if session["owner"] != account or session["closed"]:
                raise HTTPException(409, "PLACE_SESSION_UNAVAILABLE")
        try:
            matches = places.autocomplete(body.query, token)
        except (NetworkError, OSError, ValueError, KeyError, RuntimeError):
            raise HTTPException(503, "PLACES_UNAVAILABLE") from None
        with store.lock:
            session["ids"].update(item["place_id"] for item in matches)
        return {"suggestions": matches}

    @app.post("/v2/places/resolve", response_model=Place)
    def resolve_place(body: ResolvePlace, authorization: str | None = Header(None)):
        account = owner(authorization)
        token = str(body.session) if body.session else None
        limit_places(account, "resolve", 10, 60)
        if token:
            with store.lock:
                session = place_sessions.get(token)
                if (not session or session["owner"] != account or session["closed"]
                        or clock() >= session["expires"] or body.place_id not in session["ids"]):
                    raise HTTPException(409, "PLACE_SESSION_UNAVAILABLE")
                session["closed"] = True
        try:
            return places.resolve(body.place_id, token)
        except (NetworkError, OSError, ValueError, KeyError, RuntimeError):
            raise HTTPException(503, "PLACES_UNAVAILABLE") from None

    def service_pattern(route):
        segments = [
            [leg["transit"]["route_short_name"], leg["transit"]["headsign"],
             leg["from"]["id"], leg["to"]["id"]]
            for leg in route["legs"] if leg["mode"] == "SUBWAY"
        ]
        return hashlib.sha256(repr(segments).encode()).hexdigest()

    def planned_legs(route):
        cursor = _epoch(route["provider"]["queried_at"])
        legs = []
        for leg in route["legs"]:
            seconds = leg.get("provider_duration_seconds")
            departure, arrival = leg.get("provider_departure_at"), leg.get("provider_arrival_at")
            wait = None
            if leg["mode"] == "WALK":
                cursor = cursor + seconds if cursor is not None and seconds is not None else None
            else:
                if cursor is not None and departure and _epoch(departure) >= cursor:
                    wait = _epoch(departure) - cursor
                cursor = _epoch(arrival) if arrival else None
            legs.append({"mode": leg["mode"], "origin": leg["from"]["name"],
                         "destination": leg["to"]["name"], "seconds": seconds,
                         "departure_at": departure, "arrival_at": arrival,
                         "wait_before_seconds": wait})
        return legs

    @app.post("/v2/candidates", response_model=Candidates)
    def candidates(query: CandidateQuery, authorization: str | None = Header(None)):
        account = owner(authorization)
        now = clock()
        with store.lock:
            recent = [stamp for stamp in calls.get(account, []) if now - stamp < 86400]
            if len(recent) >= 40 or sum(now - stamp < 60 for stamp in recent) >= 4:
                raise HTTPException(429, "CANDIDATE_QUOTA")
            calls[account] = recent + [now]
        try:
            endpoints = [value.model_dump() if isinstance(value, Endpoint) else value
                         for value in (query.origin, query.destination)]
            if any(isinstance(value, str) and not 1 <= len(value) <= 200 for value in endpoints):
                raise HTTPException(422, "INVALID_ENDPOINT")
            result = evidence.candidates(*endpoints)
        except (NetworkError, OSError, ValueError, RuntimeError):
            raise HTTPException(503, "PROVIDER_UNAVAILABLE") from None
        request = result["request"]
        reasons = sorted({issue["code"] for issue in result.get("issues", [])})
        if reasons:
            logger.info("candidate normalization issues=%s", sorted({
                (issue["code"], issue.get("path", "")) for issue in result.get("issues", [])
            }))
        if not request:
            return {"candidate_set_id": None, "routes": [],
                    "reason": "NO_ROUTES" if not reasons or reasons == ["NO_ROUTES"] else "UNSUPPORTED_OR_INCOMPLETE"}
        key = uuid4().hex
        issue_routes = {}
        uncertain_access = set()
        provenance = {item.get("route_index"): item.get("itinerary_id")
                      for item in result.get("provenance", [])}
        for issue in result["issues"]:
            index = issue.get("route_index")
            if issue["code"] == "PROVIDER_PLATFORM_ACCESS_UNVERIFIED":
                if provenance.get(index):
                    uncertain_access.add(provenance[index])
            elif index is not None:
                issue_routes.setdefault(index, []).append(issue["code"])
        instructions = {route["id"]: [
            {"line": leg["transit"]["route_short_name"], "station": leg["from"]["name"],
             "direction": leg["transit"]["headsign"], "exit": leg["to"]["name"]}
            for leg in route["legs"] if leg["mode"] == "SUBWAY"
        ] for route in request["itineraries"]}
        expires = min(_epoch(route["provider"]["queried_at"]) for route in request["itineraries"]) + 300
        with store.lock:
            sets[key] = {"owner": account, "request": request, "instructions": instructions,
                         "expires": expires, "uncertain_access": uncertain_access,
                         "unresolved": [(f"unavailable-{index}", reasons) for index, reasons in issue_routes.items()]}
        return {"candidate_set_id": key, "expires_at": _iso(expires), "routes": [
            {"id": route["id"], "instructions": instructions[route["id"]],
             "planned_arrival_at": route.get("provider_eta"),
             "planned_seconds": (max(0, _epoch(route["provider_eta"]) - now)
                                 if route.get("provider_eta") else None),
             "first_departure_at": next((leg.get("provider_departure_at") for leg in route["legs"]
                                         if leg["mode"] == "SUBWAY"), None),
             "supported": 1 <= len(instructions[route["id"]]) <= 2,
             "access_verified": route["id"] not in uncertain_access, "legs": planned_legs(route),
             "pattern_id": service_pattern(route)}
            for route in request["itineraries"]]}

    @app.post("/v2/trips", response_model=TripState)
    def start(body: StartTrip, authorization: str | None = Header(None)):
        account = owner(authorization)
        with store.lock:
            fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
            key = body.idempotency_key
            if key and (receipt := store.creation_receipt(account, key)):
                previous, identifier = receipt
                if previous != fingerprint:
                    raise HTTPException(409, "TRIP_REQUEST_CONFLICT")
                return state(load(identifier, account))
            found = sets.get(body.candidate_set_id)
            now = clock()
            if not found or found["owner"] != account or now >= found["expires"]:
                raise HTTPException(410, "CANDIDATES_EXPIRED")
            if body.selected_route_id not in found["instructions"]:
                raise HTTPException(422, "UNKNOWN_REFERENCE")
            if key and not 1 <= len(found["instructions"][body.selected_route_id]) <= 2:
                raise HTTPException(422, "UNSUPPORTED_REFERENCE")
            route = next(item for item in found["request"]["itineraries"] if item["id"] == body.selected_route_id)
            departure = next((leg.get("provider_departure_at") for leg in route["legs"]
                              if leg["mode"] == "SUBWAY"), None)
            if key and departure and now >= _epoch(departure):
                raise HTTPException(410, "REFERENCE_DEPARTED")
            continuous = body.continuous and not body.preview
            if continuous and body.monitoring_consent is False:
                raise HTTPException(422, "MONITORING_CONSENT_REQUIRED")
            if continuous and (body.observed_at is None or not now - 60 < body.observed_at <= now + 5):
                raise HTTPException(422, "FRESH_ORIGIN_REQUIRED")
            observed_at = min(now, body.observed_at) if continuous else now
            planned = route.get("provider_eta")
            duration = max(1800, min(7200, _epoch(planned) - now + 1800)) if planned else 1800
            trip = dict(found, id=uuid4().hex, reference_id=body.selected_route_id,
                        version=1, state=body.state, state_expires=observed_at + 60,
                        evidence_expires=found["expires"],
                        expires=now + (duration if continuous else 60 * body.monitor_minutes),
                        continuous=continuous, revision=0, observed_at=observed_at, created_at=now,
                        monitoring_consent=continuous and body.monitoring_consent is True,
                        permission_revoked=False, confirmation_dismissed=False,
                        watch_lines=route_ids(found["request"]),
                        destination_id=found["request"]["destination"]["id"],
                        selected_pattern=service_pattern(route),
                        action=None, receipts={}, suppressed=[], last_sent=0, evaluation=None, platforms={},
                        preview=body.preview, pending=bool(key) or continuous, shadow_only=bool(key) or continuous)
            store.create_trip(trip, key, fingerprint, now,
                              retire_controlled=controlled.retire_for_genuine if not trip["preview"] else None)
            for old in trips.values():
                if (old["owner"] == account and old.get("preview", False) == body.preview
                        and old["state"] not in {"STOPPED", "COMPLETED", "EXPIRED"}):
                    old.update(state="STOPPED", expires=now, evaluation=None)
            trips[trip["id"]] = trip
            if not key and not continuous:
                try:
                    refresh(trip)
                except (NetworkError, OSError, ValueError, RuntimeError):
                    pass
            return state(trip)

    @app.get("/v2/trips/{identifier}", response_model=TripState)
    def get(identifier: str, authorization: str | None = Header(None)):
        with store.lock:
            return state(load(identifier, owner(authorization)))

    @app.post("/v2/trips/{identifier}/check-ins", response_model=TripState)
    def check_in(identifier: str, body: CheckIn, authorization: str | None = Header(None)):
        with store.lock:
            trip = load(identifier, owner(authorization))
            now = clock()
            if (not trip["request"] and not trip.get("continuous")) or now >= trip["expires"] or trip["state"] in {"STOPPED", "COMPLETED"} or trip.get("permission_revoked"):
                raise HTTPException(410, "TRIP_ENDED")
            if trip.get("continuous"):
                if body.observation_id and str(body.observation_id) == trip.get("observation_id"):
                    return state(trip)
                if body.observed_at is None or not trip["observed_at"] < body.observed_at <= now + 5:
                    raise HTTPException(422, "INVALID_OBSERVATION_TIME")
                if now - body.observed_at >= (90 if body.state == "WAITING" else 60):
                    raise HTTPException(422, "RIDER_EVIDENCE_EXPIRED")
            observed_at = min(now, body.observed_at) if trip.get("continuous") else now
            if body.state == "WAITING" and (not body.platform_stop_id or
                    body.platform_stop_id != trip["platforms"].get(trip["reference_id"])):
                raise HTTPException(422, "PLATFORM_REQUIRED")
            trip.update(revision=trip.get("revision", 0) + 1, observed_at=observed_at,
                        observation_id=str(body.observation_id) if body.observation_id else None,
                        pending=trip.get("continuous", False),
                        monitor_reason="AWAITING_EVALUATION",
                        state=body.state, platform=body.platform_stop_id,
                        state_expires=observed_at + (90 if body.state == "WAITING" else 60),
                        evaluation=None, confirmation=None)
            if body.state == "COMPLETED":
                trip.update(expires=now, tracker_checkpoint=None, inferred_state=None)
                store.save_ended(trip)
            elif not (trip.get("continuous") and body.state == "WAITING"):
                store.save(trip)
            if trip.get("continuous"):
                if body.state == "WAITING":
                    event = {"event_id": str(body.observation_id or uuid4()), "route_version": trip["version"],
                             "observed_at": observed_at, "received_at": now, "source": "LEGACY_CHECKIN",
                             "state": "WAITING", "platform_stop_id": body.platform_stop_id}
                    digest = hashlib.sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()
                    store.record_observations(trip, [{
                        "event_id": event["event_id"], "route_version": trip["version"],
                        "observed_at": observed_at, "received_at": now, "source": "LEGACY_CHECKIN",
                        "payload_hash": digest, "body": event,
                    }])
                return state(trip)
            try:
                refresh(trip)
            except (NetworkError, OSError, ValueError, RuntimeError):
                pass
            return state(trip)

    @app.post("/v2/trips/{identifier}/observations", response_model=ObservationAck)
    async def ingest_observations(identifier: str, request: Request, authorization: str | None = Header(None)):
        account = owner(authorization)
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > MAX_OBSERVATION_REQUEST_BYTES:
            raise HTTPException(413, "PAYLOAD_TOO_LARGE")
        raw_bytes = bytearray()
        async for chunk in request.stream():
            if len(raw_bytes) + len(chunk) > MAX_OBSERVATION_REQUEST_BYTES:
                raise HTTPException(413, "PAYLOAD_TOO_LARGE")
            raw_bytes.extend(chunk)
        try:
            payload = json.loads(raw_bytes)
        except ValueError:
            raise HTTPException(400, "INVALID_JSON") from None
        try:
            batch = ObservationBatch.model_validate(payload)
        except PydanticValidationError:
            raise HTTPException(422, "INVALID_REQUEST") from None

        with store.lock:
            trip = load(identifier, account)
            now = clock()
            if not trip.get("continuous") or not trip.get("monitoring_consent"):
                raise HTTPException(409, "MONITORING_CONSENT_REQUIRED")
            if now >= trip["expires"] or trip["state"] in {"STOPPED", "COMPLETED", "EXPIRED"}:
                raise HTTPException(410, "TRIP_ENDED")
            if trip.get("permission_revoked"):
                raise HTTPException(410, "RIDER_PERMISSION_REVOKED")
            accepted, duplicates, rejected, rows = [], [], [], []
            seen_in_batch = {}
            for event in batch.observations:
                eid = str(event.event_id)
                data = event.model_dump(mode="json")
                canonical_body = {k: v for k, v in data.items() if k != "event_id"}
                digest = hashlib.sha256(json.dumps(canonical_body, sort_keys=True).encode()).hexdigest()
                if eid in seen_in_batch:
                    if seen_in_batch[eid] == digest:
                        duplicates.append(eid)
                    else:
                        rejected.append(ObservationRejected(event_id=eid, reason="CONFLICTING_DUPLICATE_EVENT"))
                    continue
                seen_in_batch[eid] = digest
                existing_hash = store.observation_hash(trip["id"], eid)
                if existing_hash is not None:
                    if existing_hash == digest:
                        duplicates.append(eid)
                    else:
                        rejected.append(ObservationRejected(event_id=eid, reason="CONFLICTING_DUPLICATE_EVENT"))
                    continue
                if event.route_version != trip["version"]:
                    rejected.append(ObservationRejected(event_id=eid, reason="ROUTE_VERSION_MISMATCH"))
                    continue
                if event.observed_at > now + 15 or event.observed_at < trip.get("created_at", 0) - 5:
                    rejected.append(ObservationRejected(event_id=eid, reason="INVALID_OBSERVATION_TIME"))
                    continue
                location = event.source in {"IOS_BACKGROUND_LOCATION", "IOS_FOREGROUND_LOCATION"}
                position_fields = (event.latitude, event.longitude, event.horizontal_accuracy_meters,
                                   event.speed_meters_per_second, event.course_degrees)
                invalid = None
                if event.source == "LEGACY_CHECKIN" or event.permission_revoked != (event.source == "PERMISSION_STATUS"):
                    invalid = "INVALID_OBSERVATION_SOURCE"
                elif location and any(field is None for field in position_fields[:2]):
                    invalid = "MISSING_COORDINATES"
                elif location and event.horizontal_accuracy_meters is None:
                    invalid = "MISSING_ACCURACY"
                elif not location and any(field is not None for field in position_fields):
                    invalid = "UNEXPECTED_LOCATION"
                elif event.reported_line and event.source != "RIDER_CONFIRMATION":
                    invalid = "INVALID_OBSERVATION_SOURCE"
                if invalid:
                    rejected.append(ObservationRejected(event_id=eid, reason=invalid))
                    continue
                if event.source == "RIDER_CONFIRMATION" and not event.confirmation_declined and not event.reported_line:
                    rejected.append(ObservationRejected(event_id=eid, reason="MISSING_LINE_CONFIRMATION"))
                    continue
                stored = dict(data, event_id=eid, received_at=now)
                rows.append({
                    "event_id": eid, "route_version": event.route_version,
                    "observed_at": event.observed_at, "received_at": now,
                    "source": event.source, "payload_hash": digest, "body": stored,
                })
                accepted.append(eid)

            if rows:
                updated = dict(trip, revision=trip.get("revision", 0) + 1,
                               last_received_at=now, evaluation=None, inferred_state=None,
                               pending=True, monitor_reason="AWAITING_EVALUATION")
                revoked = any(row["body"]["permission_revoked"] for row in rows)
                if revoked:
                    # Do not retain queued coordinates that arrive with a revocation.
                    kept = [row for row in rows if row["body"]["permission_revoked"]]
                    purged = {row["event_id"] for row in rows if not row["body"]["permission_revoked"]}
                    accepted = [eid for eid in accepted if eid not in purged]
                    rejected.extend(ObservationRejected(event_id=eid, reason="RIDER_PERMISSION_REVOKED")
                                    for eid in sorted(purged))
                    rows = kept
                    updated.update(permission_revoked=True, state="UNKNOWN", tracker_checkpoint=None,
                                   physical_state="UNKNOWN_OR_DIVERGED", monitor_reason="RIDER_PERMISSION_REVOKED")
                if any(row["source"] == "RIDER_CONFIRMATION" and row["body"]["confirmation_declined"] for row in rows):
                    updated["confirmation_dismissed"] = True
                store.record_observations(updated, rows, purge_existing=revoked)
                trip.update(updated)
            projected = state(trip)
            return {
                "accepted": accepted,
                "duplicates": duplicates,
                "rejected": rejected,
                "observation_revision": trip.get("revision", 0),
                "lifecycle": projected["lifecycle"],
                "rider_phase": projected["rider_phase"],
                "monitoring_health": projected["monitoring_health"],
                "monitoring_reason": projected["monitoring_reason"],
            }

    @app.post("/v2/trips/{identifier}/recommendations/{recommendation}/actions", response_model=TripState)
    def act(identifier: str, recommendation: str, body: Action, authorization: str | None = Header(None)):
        with store.lock:
            trip = load(identifier, owner(authorization))
            fingerprint = [recommendation, body.route_version, body.action]
            receipt = trip["receipts"].get(body.idempotency_key)
            if receipt is not None:
                if receipt != fingerprint:
                    raise HTTPException(409, "IDEMPOTENCY_CONFLICT")
                return state(trip)
            if trip.get("continuous"):
                raise HTTPException(409, "SHADOW_ONLY")
            if trip["version"] != body.route_version:
                raise HTTPException(409, "ROUTE_SUPERSEDED")
            if (not trip.get("evaluation") or trip["evaluation"]["recommendation_id"] != recommendation or
                    _epoch(trip["evaluation"]["expires_at"]) <= clock()):
                raise HTTPException(410, "RECOMMENDATION_EXPIRED")
            try:
                refresh(trip)
            except (NetworkError, OSError, ValueError, RuntimeError):
                trip["evaluation"] = None
            value = trip["evaluation"]
            if not value or value["recommendation_id"] != recommendation:
                raise HTTPException(410, "RECOMMENDATION_EXPIRED")
            if body.action == "SWITCH":
                trip["reference_id"] = value["advice"]["route_id"]
                trip["version"] += 1
                trip["evaluation"] = None
            if body.action != "DISMISS" and value["event_family"] not in trip["suppressed"]:
                trip["suppressed"].append(value["event_family"])
            logger.info("trip action accepted action=%s", body.action)
            trip["action"] = body.action
            trip["evaluation"] = None
            if body.action == "SWITCH":
                trip["state"] = "UNKNOWN"
                trip["state_expires"] = clock()
            trip["receipts"][body.idempotency_key] = fingerprint
            store.save(trip)
            return state(trip)

    @app.delete("/v2/trips/{identifier}", response_model=TripState)
    def end(identifier: str, authorization: str | None = Header(None)):
        with store.lock:
            trip = load(identifier, owner(authorization))
            trip.update(state="STOPPED", expires=min(clock(), trip["expires"]), evaluation=None,
                        tracker_checkpoint=None, inferred_state=None, physical_state="ENDED")
            store.save_ended(trip)
            trips.pop(identifier, None)
            return state(trip)

    @app.put("/v2/device")
    def register_device(body: dict, authorization: str | None = Header(None)):
        account = owner(authorization)
        value = body.get("token")
        if not isinstance(value, str) or not 32 <= len(value) <= 256 or not all(c in "0123456789abcdefABCDEF" for c in value):
            raise HTTPException(422, "INVALID_DEVICE_TOKEN")
        with store.lock:
            device_tokens[account] = value
        return {"registered": True}

    @app.delete("/v2/device")
    def unregister_device(authorization: str | None = Header(None)):
        account = owner(authorization)
        with store.lock:
            device_tokens.pop(account, None)
        return {"registered": False}

    def controlled_owner(authorization):
        account = owner(authorization)
        if controlled_cipher is None:
            raise HTTPException(503, "CONTROLLED_DISABLED")
        return account

    @app.put("/v2/device/controlled")
    def controlled_register(body: Registration, authorization: str | None = Header(None),
                            x_installation_secret: str | None = Header(None)):
        account = controlled_owner(authorization)
        return {"generation": controlled.register(account, x_installation_secret, body)}

    @app.delete("/v2/device/controlled/{installation}", status_code=204)
    def controlled_revoke(installation: str, authorization: str | None = Header(None),
                          x_installation_secret: str | None = Header(None)):
        account = controlled_owner(authorization)
        controlled.revoke(account, x_installation_secret, installation)

    @app.post("/v2/controlled-sessions", response_model=SessionView)
    def controlled_enroll(body: SessionInput, authorization: str | None = Header(None),
                          x_installation_secret: str | None = Header(None)):
        account = controlled_owner(authorization)
        return controlled.enroll(account, x_installation_secret, body)

    @app.delete("/v2/controlled-sessions/{sid}", status_code=204)
    def controlled_stop(sid: str, authorization: str | None = Header(None),
                        x_installation_secret: str | None = Header(None)):
        account = controlled_owner(authorization)
        controlled.stop(account, x_installation_secret, sid)

    @app.get("/v2/controlled-sessions/{sid}/recommendations/{rid}", response_model=RecommendationView,
             response_model_exclude_none=True)
    def controlled_read(sid: str, rid: str, authorization: str | None = Header(None),
                        x_installation_secret: str | None = Header(None)):
        account = controlled_owner(authorization)
        return controlled.recommendation(account, x_installation_secret, sid, rid)

    @app.post("/v2/controlled-sessions/{sid}/recommendations/{rid}/actions", response_model=RecommendationView,
              response_model_exclude_none=True)
    def controlled_choice(sid: str, rid: str, body: Choice, authorization: str | None = Header(None),
                          x_installation_secret: str | None = Header(None)):
        account = controlled_owner(authorization)
        return controlled.recommendation(account, x_installation_secret, sid, rid, body)

    return app
