"""Local and staging HTTP interface. Live dependencies can be injected for tests."""
from contextlib import asynccontextmanager
from copy import deepcopy
import hashlib
import hmac
import logging

import httpx
import os
from threading import Event, Thread
import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from jsonschema import ValidationError

from stayorswitch.app_evaluation import evaluate_app
from stayorswitch.baseline import evaluate_integration
from stayorswitch.integration import integrate_supplied
from stayorswitch.matching import _epoch, _iso
from stayorswitch.network import NetworkError

from .contracts import Candidates, Place, PlacesMatches, TripState
from .places import Places
from .decisions import present
from .feeds import LiveEvidence
from .store import Store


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


class CheckIn(Input):
    state: Literal["AT_ORIGIN", "WALKING", "WAITING", "ON_TRAIN", "UNKNOWN", "COMPLETED"]
    platform_stop_id: str | None = None


class Action(Input):
    action: Literal["STAY", "SWITCH", "DISMISS"]
    route_version: int
    idempotency_key: str = Field(min_length=8, max_length=100)


def create_app(*, places=None, evidence=None, token=None, database=None, clock=time.time, push=None, rider_advice=False):
    trips, sets, device_tokens, calls = {}, {}, {}, {}
    stop = Event()
    tokens = [item.strip() for item in (token or os.getenv("STAYORSWITCH_TOKENS", "")).split(",") if item.strip()]
    store = Store(database or os.getenv("STAYORSWITCH_DB", "backend/local/trips.sqlite3"))
    evidence = evidence or LiveEvidence()
    places = places or Places()
    place_sessions = {}
    place_calls = {}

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
        # Use unfiltered first-leg raw departures where known, because a rider
        # might board a train screened out by the conservative model.
        if trip["state"] == "WAITING":
            for route in result["matching"]["itineraries"]:
                if route["id"] != trip["reference_id"]:
                    continue
                first = next((leg for leg in route["legs"] if leg["mode"] == "SUBWAY"), {})
                departures = [_epoch(item["departure_at"]) for item in first.get("candidates", [])]
                if departures:
                    trip["state_expires"] = min(trip["state_expires"], min(departures))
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
                        current["notification"]["reason"], not rider_advice)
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
        status = "ACCEPTED"
        try:
            if push(device, value) is False:
                device_tokens.pop(trip["owner"], None)
                status = "TOKEN_REJECTED"
        except (httpx.HTTPError, OSError, RuntimeError):
            status = "UNCONFIRMED"
            logger.warning("APNs dispatch was not confirmed")
        store.finish_push(trip["id"], family, status)

    def tick():
        with store.lock:
            identifiers = list(trips)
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
                    store.save(trip)
                    trips.pop(identifier, None)
                    continue
                if trip.get("pending"):
                    snapshot = deepcopy(trip)
                else:
                    snapshot = None
                if snapshot is None and trip.get("shadow_only"):
                    continue
                if snapshot is None:
                    try:
                        refresh(trip)
                        maybe_push(trip)
                    except (NetworkError, OSError, ValueError, RuntimeError):
                        trip["evaluation"] = None
                        trip["confirmation"] = None
                    continue
            try:
                refresh(snapshot)
            except (NetworkError, OSError, ValueError, RuntimeError):
                snapshot["evaluation"] = None
            with store.lock:
                if all(trip[key] == snapshot[key] for key in ("state", "version", "expires")):
                    trip.update(evaluation=snapshot["evaluation"], pending=False,
                                platforms=snapshot["platforms"], state_expires=snapshot["state_expires"])
                else:
                    trip["pending"] = False

    def worker():
        while not stop.wait(10):
            tick()

    @asynccontextmanager
    async def lifespan(_):
        stop.clear()
        thread = Thread(target=worker, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=2)
            if not thread.is_alive():
                store.close()

    app = FastAPI(title="StayOrSwitch", version="2.0", lifespan=lifespan)
    app.state.monitor_tick = tick

    @app.middleware("http")
    async def request_id(request, call_next):
        response = await call_next(request)
        response.headers["X-Request-ID"] = uuid4().hex
        return response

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

    def state(trip):
        status = trip["state"]
        if status not in {"STOPPED", "COMPLETED"}:
            if clock() >= trip["expires"]:
                status = "EXPIRED"
            elif status in {"AT_ORIGIN", "WAITING"} and clock() >= trip["state_expires"]:
                status = "UNKNOWN"
        return {"trip_id": trip["id"], "reference_id": trip["reference_id"],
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
    def session(authorization: str | None = Header(None)):
        owner(authorization)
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
            for key in ((account, operation), (None, operation)):
                recent = [stamp for stamp in place_calls.get(key, []) if now - stamp < 86400]
                limit = int(os.getenv("STAYORSWITCH_PLACES_DAILY_CAP", "250")) if key[0] is None else day
                if len(recent) >= limit or (key[0] and sum(now - stamp < 60 for stamp in recent) >= minute):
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
        if not request:
            return {"candidate_set_id": None, "routes": [],
                    "reason": "UNSUPPORTED_OR_INCOMPLETE" if result.get("issues") else "NO_ROUTES"}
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
            trip = dict(found, id=uuid4().hex, reference_id=body.selected_route_id,
                        version=1, state=body.state, state_expires=now + 60,
                        evidence_expires=found["expires"], expires=now + 60 * body.monitor_minutes,
                        action=None, receipts={}, suppressed=[], last_sent=0, evaluation=None, platforms={},
                        preview=body.preview, pending=bool(key), shadow_only=bool(key))
            store.create_trip(trip, key, fingerprint, now)
            for old in trips.values():
                if (old["owner"] == account and old.get("preview", False) == body.preview
                        and old["state"] not in {"STOPPED", "COMPLETED", "EXPIRED"}):
                    old.update(state="STOPPED", expires=now, evaluation=None)
            trips[trip["id"]] = trip
            if not key:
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
            if not trip["request"] or now >= trip["expires"] or trip["state"] in {"STOPPED", "COMPLETED"}:
                raise HTTPException(410, "TRIP_ENDED")
            if body.state == "WAITING" and (not body.platform_stop_id or
                    body.platform_stop_id != trip["platforms"].get(trip["reference_id"])):
                raise HTTPException(422, "PLATFORM_REQUIRED")
            trip.update(state=body.state, platform=body.platform_stop_id,
                        state_expires=now + (90 if body.state == "WAITING" else 60),
                        evaluation=None, confirmation=None)
            if body.state == "COMPLETED":
                trip["expires"] = now
            store.save(trip)
            try:
                refresh(trip)
            except (NetworkError, OSError, ValueError, RuntimeError):
                pass
            return state(trip)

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
            trip.update(state="STOPPED", expires=min(clock(), trip["expires"]), evaluation=None)
            store.save(trip)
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

    return app
