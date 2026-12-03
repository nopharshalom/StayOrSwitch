"""Continuous shadow work. Provider itineraries stay in process memory."""
from copy import deepcopy
import hashlib
import json

from stayorswitch.matching import _epoch, _iso
from stayorswitch.mta import snapshot_status


def pause_reason(trip, now):
    if trip["state"] not in {"AT_ORIGIN", "WAITING"}:
        return "RIDER_PHASE_UNSUPPORTED"
    if now >= trip["state_expires"]:
        return "RIDER_EVIDENCE_EXPIRED"
    if not trip.get("request") or now >= trip["evidence_expires"]:
        return "ROUTE_CONTEXT_UNAVAILABLE"
    return None


def challengers(value):
    stay = value["estimates_seconds"].get(value["reference_id"])
    gain = value["advice"].get("estimated_savings_seconds")
    gate = value["notification"]["reason"]
    result = {}
    for name, allow_no_incident, absolute in (
        ("relative_without_incident", True, 0),
        ("relative_and_three_minutes", False, 180),
        ("combined_without_incident", True, 180),
    ):
        passes_gate = gate == "ELIGIBLE" or allow_no_incident and gate == "NO_RELEVANT_INCIDENT"
        eligible = bool(passes_gate and stay and gain is not None and gain >= max(0.1 * stay, absolute))
        result[name] = {"eligible": eligible,
                        "reason": "ELIGIBLE" if eligible else "BELOW_THRESHOLD" if passes_gate else gate}
    return result


def evaluate_shadow(trip, now, evidence, refresh):
    reason = pause_reason(trip, now())
    if reason is None:
        refresh(trip)
        reason = pause_reason(trip, now())
        value = trip.get("evaluation")
        if reason is None and value:
            reason = ("EVALUATED" if value["raw_estimates_seconds"].get(trip["reference_id"]) is not None
                      else "STAY_TIMING_UNAVAILABLE")
            feeds = trip.get("monitor_feeds", value["feed_status"])
        else:
            feeds = []
    else:
        trip["evaluation"] = None
        # Continue observing relevant public feeds during the session, even when
        # the rider's remaining route cannot safely be scored.
        snapshots = evidence.watch(trip["watch_lines"]) if hasattr(evidence, "watch") else []
        cutoff = _iso(now())
        latest = {}
        for snapshot in sorted(snapshots, key=lambda item: _epoch(item["fetched_at"])):
            latest[snapshot["feed_id"]] = snapshot
        feeds = [{"feed_id": item["feed_id"], "fetched_at": item["fetched_at"],
                  "source_updated_at": item.get("source_updated_at"),
                  "status": snapshot_status(item, cutoff)} for item in latest.values()]
    return reason or "EVIDENCE_UNAVAILABLE", feeds


def trace_for(trip, reason, feeds, cutoff):
    value = trip.get("evaluation")
    row = {
        "cutoff": _iso(cutoff), "route_version": trip["version"],
        "observation_revision": trip["revision"], "rider_phase": trip["state"],
        "reason": reason, "feed_status": feeds, "journey_kind": "registered",
    }
    if value:
        for key in ("cutoff", "reference_id", "profile_seal", "raw_estimates_seconds",
                    "adjusted_estimates_seconds", "historical_endpoint_counts",
                    "route_evidence", "comparison", "advice", "notification"):
            row[key] = value[key]
        row["notification_challengers"] = challengers(value)
    fingerprint = hashlib.sha256(json.dumps(
        {key: value for key, value in row.items() if key != "cutoff"},
        sort_keys=True,
    ).encode()).hexdigest()
    return fingerprint, row
