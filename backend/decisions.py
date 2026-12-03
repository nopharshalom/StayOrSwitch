"""Project model evidence and apply the pilot notification policy."""
from stayorswitch.matching import _epoch, _iso

REACTION_SECONDS = 30
DELIVERY_HEADROOM_SECONDS = 30


def present(result, trip):
    cutoff = _epoch(result["cutoff"])
    advice = result["advice"]
    model = result["forecasts"]["incident_profile"]
    raw = result["forecasts"]["mta"]
    displayed = raw if advice.get("forecast_source") == "raw" else model
    routes = {route["id"]: route for route in displayed["routes"]}
    route_id = advice.get("route_id")
    route = routes.get(route_id, {})
    legs = route.get("selected_legs", [])
    alternative = route.get("total_duration_seconds")
    raw_routes = {route["id"]: route for route in raw["routes"]}
    raw_stay = raw_routes.get(trip["reference_id"], {}).get("total_duration_seconds")
    raw_alt = raw_routes.get(route_id, {}).get("total_duration_seconds")
    slack = min((leg["boarding_gate"]["slack_seconds"] - leg["boarding_gate"]["margin_seconds"]
                 for leg in legs), default=0)
    used = {leg["feed_id"] for rid in (trip["reference_id"], route_id)
            for leg in routes.get(rid, {}).get("selected_legs", [])}
    freshness_deadline = float("inf")
    for item in result["matching"]["feed_status"]:
        if item["feed_id"] in used and item["source_updated_at"] and item["fetched_at"]:
            freshness_deadline = min(freshness_deadline, _epoch(item["source_updated_at"]) + 180,
                                     _epoch(item["fetched_at"]) + 180)
        elif item["feed_id"] == "subway-alerts" and item["fetched_at"]:
            freshness_deadline = min(freshness_deadline, _epoch(item["fetched_at"]) + 300)
    expires = min(freshness_deadline, trip["expires"], trip["state_expires"], trip["evidence_expires"],
                  cutoff + max(0, slack - REACTION_SECONDS))
    reason = "NO_STRICT_SWITCH"
    if advice["action"] == "SWITCH" and advice["basis"] == "STRICT":
        if raw_stay is None or raw_alt is None or raw_stay - raw_alt < 0.10 * raw_stay:
            reason = "RAW_NOT_CORROBORATED"
        elif expires < cutoff + DELIVERY_HEADROOM_SECONDS:
            reason = "INSUFFICIENT_RESPONSE_TIME"
        elif {route_id, trip["reference_id"]} & trip.get("uncertain_access", set()):
            reason = "PLATFORM_ACCESS_UNVERIFIED"
        elif not legs or not trip["instructions"].get(route_id) or any(
                not item["direction"] for item in trip["instructions"][route_id]):
            reason = "NO_ACTIONABLE_INSTRUCTIONS"
        elif not route["context"]["incident_ids"] and not routes[trip["reference_id"]]["context"]["incident_ids"]:
            reason = "NO_RELEVANT_INCIDENT"
        else:
            reason = "ELIGIBLE"
    incidents = sorted(set(route.get("context", {}).get("incident_ids", [])) |
                       set(routes.get(trip["reference_id"], {}).get("context", {}).get("incident_ids", [])))
    return {
        "data_mode": "live", "trip_id": trip["id"], "route_version": trip["version"],
        "reference_id": trip["reference_id"], "cutoff": result["cutoff"],
        "expires_at": _iso(expires), "profile_seal": result["profile_seal"],
        "estimates_seconds": {rid: item["total_duration_seconds"] for rid, item in routes.items()},
        "raw_estimates_seconds": {item["id"]: item.get("total_duration_seconds") for item in raw["routes"]},
        "adjusted_estimates_seconds": {item["id"]: item.get("total_duration_seconds") for item in model["routes"]},
        "historical_endpoint_counts": {item["id"]: item.get("profile_supported_endpoint_count", 0)
                                       for item in model["routes"]},
        "route_evidence": {rid: item["reason_codes"] + (
            ["PLATFORM_ACCESS_UNVERIFIED"] if rid in trip.get("uncertain_access", set()) else []
        ) for rid, item in routes.items()},
        "comparison": result["comparison"], "advice": advice, "user_action": trip.get("action"),
        "notification": {"eligible": reason == "ELIGIBLE", "reason": reason},
        "instructions": trip["instructions"].get(route_id) if alternative is not None else None,
        "feed_status": [item for item in result["matching"]["feed_status"]
                        if item["feed_id"] in used or item["feed_id"] == "subway-alerts"],
        "event_family": incidents[0] if incidents else None,
        "recommendation_id": None,
    }
