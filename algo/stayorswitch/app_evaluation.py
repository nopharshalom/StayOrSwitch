"""Model-backed evaluation of normalized, explicitly selected subway routes."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from data.delay_profiles import IncidentIndex

from .boarding_safe import predict_routes
from .commuter_advice import commuter_advice
from .matching import _epoch, _iso, match_request
from .severe import MODES, decide


def training_cutoff(estimator):
    recorded = estimator.profile.get("training_cutoff_at")
    if recorded is not None:
        return _epoch(recorded)
    last_day = date.fromisoformat(estimator.config["splits"]["train"][-1])
    return datetime.combine(
        last_day + timedelta(days=1), time.min,
        tzinfo=ZoneInfo(estimator.config["timezone"]),
    ).timestamp()


def unavailable_route(identifier, reasons, mode, **details):
    return {
        "id": identifier, "status": "UNAVAILABLE", "mode": mode,
        "eta": None, "total_duration_seconds": None, "timing_eligible": False,
        "comparison_eligible": False, "selected_legs": [], "rejected": [],
        "leg_candidate_counts": [], "components": None, "reason_codes": reasons,
        "context": {"state": "UNKNOWN", "evidence_status": "UNKNOWN",
                    "incident_ids": [], "severe_incident_ids": [], "ambiguous_scope": True},
        "severe_incident_ids": [], **details,
    }


def assemble_template(route, report, static_data, origin, destination):
    """Use matching to resolve geometry, and leave train selection to prediction."""
    blocking = {"STALE_PROVIDER_DATA", "PROVIDER_DATA_AFTER_DECISION"}
    reasons = blocking.intersection(report["reason_codes"])
    if reasons:
        return None, sorted(reasons)

    walking = [0]
    legs = []
    for leg, matched in zip(route["legs"], report["legs"], strict=True):
        if leg["mode"] == "WALK":
            duration = leg["provider_duration_seconds"]
            if duration is None:
                return None, ["MISSING_WALK_DURATION"]
            walking[-1] += duration
            continue
        if leg["mode"] != "SUBWAY" or "UNSUPPORTED_TRANSIT_AGENCY" in matched["reason_codes"]:
            return None, ["UNSUPPORTED_TRANSIT"]
        if "MISSING_TRANSFER_WALK" in matched["reason_codes"]:
            return None, ["MISSING_TRANSFER_WALK"]
        feeds = matched.get("required_feed_ids", [])
        if len(feeds) != 1:
            return None, ["UNRESOLVED_SERVICE_FEED"]
        boarding = matched["boarding_station"]
        alighting = matched["alighting_station"]
        # Timed candidates can corroborate geometry. Use static stop order as
        # well so a missed connection does not itself prevent template assembly.
        label = leg["transit"]["route_short_name"].upper()
        lines = {rid for rid, info in static_data.get("routes", {}).items()
                 if rid.upper() == label or (info.get("short_name") or "").upper() == label}
        lines = lines or {label}
        allowed = []
        for candidate in matched.get("geometry_candidates", []):
            if candidate["route_id"] in lines:
                allowed.append((candidate["route_id"], candidate["boarding_stop_id"],
                                candidate["alighting_stop_id"]))
        for rid in lines:
            for pattern in static_data.get("route_patterns", {}).get(rid, []):
                allowed.extend((rid, start, end)
                               for i, start in enumerate(pattern)
                               if start in boarding["platform_stop_ids"]
                               for end in pattern[i + 1:]
                               if end in alighting["platform_stop_ids"])
        pairs = {(start, end) for _, start, end in allowed
                 if start[-1:] in {"N", "S"} and start[-1:] == end[-1:]}
        if len(pairs) != 1:
            return None, ["DIRECTIONAL_PLATFORMS_UNRESOLVED"]
        start, end = pairs.pop()
        services = sorted({rid for rid, a, b in allowed if (a, b) == (start, end)})
        legs.append({"route_id": services[0], "route_ids": services, "feed_id": feeds[0],
                     "from_stop_id": start, "to_stop_id": end})
        walking.append(0)
    if not 1 <= len(legs) <= 2:
        return None, ["UNSUPPORTED_SUBWAY_LEG_COUNT"]
    if route["legs"][0]["mode"] != "WALK" and origin.get("mta_stop_id") != legs[0]["from_stop_id"]:
        return None, ["MISSING_ACCESS_WALK"]
    if route["legs"][-1]["mode"] != "WALK" and destination.get("mta_stop_id") != legs[-1]["to_stop_id"]:
        return None, ["MISSING_EGRESS_WALK"]
    return {"id": route["id"], "access_walk_seconds": walking[0],
            "egress_walk_seconds": walking[-1], "transfer_walk_seconds": walking[1:-1],
            "legs": legs}, []


def evaluate_app(request, static_data, snapshots, estimator, *, unavailable=()):
    """Return internal forecasts and advice; the API projects these for riders."""
    cutoff = _epoch(request["decision_time"])
    if cutoff < training_cutoff(estimator):
        raise ValueError("Decision precedes the profile training boundary.")
    matching = match_request(request, static_data, snapshots, include_geometry=True)
    templates, unresolved = [], list(unavailable)
    for route, match in zip(request["itineraries"], matching["itineraries"], strict=True):
        template, reasons = assemble_template(route, match, static_data, request["origin"], request["destination"])
        if template is None:
            unresolved.append((route["id"], reasons))
        else:
            templates.append(template)
    alerts = IncidentIndex([s for s in snapshots if s.get("kind") == "alerts"])
    reference = request["current_itinerary_id"]
    forecasts = {}
    for mode in MODES:
        prediction = predict_routes(
            snapshots, templates, cutoff, mode=mode, estimator=estimator, incident_index=alerts,
        ) if templates else {"mode": mode, "cutoff": cutoff, "routes": [], "feed_states": {}}
        prediction["routes"].extend(unavailable_route(rid, codes, mode) for rid, codes in unresolved)
        forecasts[mode] = prediction
    model, raw = forecasts["incident_profile"], forecasts["mta"]
    comparison = decide(model, reference, switch_margin_seconds=0, require_severe=False)["strict_decision"]
    advice = (commuter_advice(model, raw, reference)
              if reference in {r["id"] for r in model["routes"]}
              else {"action": "UNDETERMINED", "route_id": None, "basis": "NO_REFERENCE"})
    chosen_mode = raw if advice.get("forecast_source") == "raw" else model
    routes = {r["id"]: r for r in chosen_mode["routes"]}
    stay = routes.get(reference, {}).get("total_duration_seconds")
    chosen = routes.get(advice["route_id"], {}).get("total_duration_seconds")
    advice = dict(advice, estimated_savings_seconds=stay - chosen
                  if advice["action"] == "SWITCH" and stay is not None and chosen is not None else None)
    return {"cutoff": _iso(cutoff), "forecasts": forecasts, "comparison": comparison,
            "advice": advice, "matching": matching, "profile_seal": estimator.seal,
            "matched_templates": templates}
