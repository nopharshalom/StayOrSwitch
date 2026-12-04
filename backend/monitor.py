"""Continuous shadow work and Milestone 4A rider-state tracking.

Provider itineraries stay in process memory. Shadow traces and persisted
tracker checkpoints exclude raw GPS coordinates.
"""
import hashlib
import json

from stayorswitch.matching import _epoch, _iso
from stayorswitch.mta import snapshot_status
from stayorswitch.rider_tracker import advance_tracker
from stayorswitch.remaining_evidence import project_remaining

_REMAINING_PHASES = {"BOARDING_UNCERTAIN", "POSSIBLY_RIDING", "RIDING", "APPROACHING_TRANSFER"}

_ON_TRAIN_PHASES = {
    "NEAR_STATION", "APPROACHING_STATION", "BOARDING_UNCERTAIN",
    "POSSIBLY_RIDING", "RIDING", "APPROACHING_TRANSFER", "TRANSFERRING",
}


def pause_reason(trip, now):
    if trip.get("permission_revoked"):
        return "RIDER_PERMISSION_REVOKED"
    inferred = trip.get("inferred_state")
    if inferred and inferred.get("rider_evidence_expires_at") and now >= _epoch(inferred["rider_evidence_expires_at"]):
        return "RIDER_EVIDENCE_EXPIRED"
    if trip["state"] in _ON_TRAIN_PHASES:
        return "ON_TRAIN_SHADOW_RESEARCH" if trip.get("monitoring_consent") else "RIDER_PHASE_UNSUPPORTED"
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


def _feed_summary(snapshots, cutoff):
    latest = {}
    for snapshot in sorted(snapshots, key=lambda item: _epoch(item["fetched_at"])):
        latest[snapshot["feed_id"]] = snapshot
    return [{"feed_id": item["feed_id"], "fetched_at": item["fetched_at"],
             "source_updated_at": item.get("source_updated_at"),
             "status": snapshot_status(item, cutoff)} for item in latest.values()]


def evaluate_shadow(trip, now, evidence, refresh, observations=()):
    # Update rider tracker whenever observation stream or checkpoint exists,
    # while leaving explicit pre-boarding/legacy check-in flows untouched.
    watch_lines = trip.get("watch_lines", [])
    snapshots = evidence.watch(watch_lines) if hasattr(evidence, "watch") else []
    history = evidence.history(watch_lines) if hasattr(evidence, "history") else snapshots
    static_data = evidence.static_data() if hasattr(evidence, "static_data") else getattr(evidence, "static", {}) or {}
    segments = (trip.get("directional_segments") or {}).get(trip["reference_id"], [])

    cutoff_now = now()
    if (observations or trip.get("tracker_checkpoint")) and trip["state"] not in {"WALKING", "ON_TRAIN", "STOPPED", "COMPLETED", "EXPIRED"}:
        inferred, checkpoint = advance_tracker(
            static_data=static_data,
            snapshots=history,
            intended_segments=segments,
            observations=observations,
            cutoff=cutoff_now,
            route_context={
                "trip_id": trip["id"],
                "destination_id": trip.get("destination_id", ""),
                "intended_route_id": trip["reference_id"],
                "route_version": trip["version"],
                "observation_revision": trip.get("revision", 0),
                "origin_observed_at": trip.get("observed_at"),
                "watch_lines": watch_lines,
                "permission_revoked": trip.get("permission_revoked", False),
                "history_lost": trip.get("history_lost", False),
            },
            previous_checkpoint=trip.get("tracker_checkpoint"),
            reconstruction=False,
        )
        trip["inferred_state"] = inferred
        trip["tracker_checkpoint"] = checkpoint
        trip["physical_state"] = inferred["physical_state"]
        if inferred["rider_phase"] not in {"AT_ORIGIN", "WAITING"} or observations:
            trip["state"] = inferred["rider_phase"]

    if (trip.get("monitoring_consent") and not trip.get("permission_revoked") and not trip.get("preview")
            and (trip.get("inferred_state") or {}).get("rider_phase") in _REMAINING_PHASES):
        trip["remaining_work"] = project_remaining(
            trip, trip["inferred_state"], history, static_data, getattr(evidence, "estimator", None))
    reason = pause_reason(trip, cutoff_now)
    if trip.get("inferred_state") and trip["inferred_state"]["rider_phase"] not in {"AT_ORIGIN", "WAITING"}:
        reason = reason or "RIDER_PHASE_UNSUPPORTED"
    if reason is None:
        refresh(trip)
        reason = pause_reason(trip, now())
        value = trip.get("evaluation")
        if reason is None and value:
            reason = ("EVALUATED" if value["raw_estimates_seconds"].get(trip["reference_id"]) is not None
                      else "STAY_TIMING_UNAVAILABLE")
            feeds = trip.get("monitor_feeds", value["feed_status"])
        else:
            feeds = _feed_summary([s for s in snapshots if _epoch(s["fetched_at"]) <= cutoff_now], _iso(cutoff_now))
    else:
        trip["evaluation"] = None
        feeds = _feed_summary([s for s in snapshots if _epoch(s["fetched_at"]) <= cutoff_now], _iso(cutoff_now))
    return reason or "EVIDENCE_UNAVAILABLE", feeds


def trace_for(trip, reason, feeds, cutoff):
    value = trip.get("evaluation")
    row = {
        "cutoff": _iso(cutoff), "route_version": trip["version"],
        "observation_revision": trip["revision"], "rider_phase": trip["state"],
        "physical_state": trip.get("physical_state"),
        "reason": reason, "feed_status": feeds, "journey_kind": "registered",
    }
    inferred = trip.get("inferred_state")
    if inferred:
        # Keep raw GPS coordinates out of shadow_traces; record only discretized summaries.
        row["rider_inference"] = {
            "physical_state": inferred["physical_state"],
            "occupancy_confidence": inferred["occupancy_confidence"],
            "boarding_evidence": inferred["boarding_evidence"],
            "physical_occupancy_established": inferred["physical_occupancy_established"],
            "singleton_compatible_train_id": inferred["singleton_compatible_train_id"],
            "confirmed_train_id": inferred["confirmed_train_id"],
            "plausible_train_ids": [item["canonical_id"] for item in inferred["plausible_trains"]],
            "still_waiting_plausible": inferred["still_waiting_plausible"],
            "off_plan_plausible": inferred["off_plan_plausible"],
            "broad_ambiguity": inferred["broad_ambiguity"],
            "is_reconstruction": inferred["is_reconstruction"],
            "retroactive_advice_blocked": inferred["retroactive_advice_blocked"],
            "abstention_reasons": inferred["abstention_reasons"],
        }
    if value:
        for key in ("cutoff", "reference_id", "profile_seal", "raw_estimates_seconds",
                    "adjusted_estimates_seconds", "historical_endpoint_counts",
                    "route_evidence", "comparison", "advice", "notification"):
            row[key] = value[key]
        row["notification_challengers"] = challengers(value)
    fingerprint = hashlib.sha256(json.dumps(
        {key: val for key, val in row.items() if key != "cutoff"},
        sort_keys=True,
    ).encode()).hexdigest()
    return fingerprint, row
