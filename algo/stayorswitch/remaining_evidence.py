"""Project independently sourced corridor and MTA evidence for the on-train evaluator."""
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path as FilePath

from data.delay_profiles import IncidentIndex

from .app_evaluation import training_cutoff
from .matching import _choose_snapshots, _epoch, _iso, _timing_candidate, _trip_observation_reason
from .mta import ALERTS_FEED_ID, snapshot_status
from .remaining_journey import Call, Connection, Evidence, Hypothesis, Path, Walk, evaluate_remaining
from .rider_tracker import _train_run_identity
from .severe import _context_is_fresh, _correction, _incident_context, _no_service_conflict, _text_no_service_conflict

MANIFEST = FilePath(__file__).resolve().parents[2] / "data/config/court-square-borough-hall-v1.json"
MAX_RUNS_PER_FEED = 512


def _point(value, provenance="MTA_POINT_FORECAST"):
    return Call(_epoch(value), None, None, provenance)


def _run_index(frame):
    runs = {}
    for trip in frame.get("trips", ()):
        identity, qualified = _train_run_identity(trip)
        if identity in runs:
            runs[identity] = None
        else:
            runs[identity] = trip if qualified else None
    return runs


def _served_call(run, stop, cutoff):
    matches = [call for call in run["stop_updates"] if call["stop_id"] == stop]
    if len(matches) != 1:
        return None, "OCCUPIED_STOP_MISSING_OR_AMBIGUOUS"
    call = matches[0]
    if call.get("schedule_relationship") in {"SKIPPED", "NO_DATA"}:
        return None, "OCCUPIED_STOP_SKIPPED_OR_NO_DATA"
    arrival = call.get("arrival_time")
    if arrival is None:
        return None, "TRUE_OCCUPIED_ARRIVAL_REQUIRED"
    if _epoch(arrival) <= cutoff:
        return None, "OCCUPIED_EXIT_PASSED_OR_AT_CUTOFF"
    return _point(arrival), None


def _path(row, destination, bound, static, manifest):
    transfer = row["transfer_walk"]
    egress = row["egress"]
    transfer_record = row["published_transfer"]
    minimum = float(transfer_record["min_transfer_time"])
    known_transfer = any(all(record.get(key) == value for key, value in transfer_record.items())
                         for record in static.get("transfers", ()))
    reason = None
    if static.get("sha256") != manifest["static"]["sha256"] or not known_transfer:
        reason = "STATIC_TRANSFER_PROVENANCE_UNVERIFIED"
    elif not bound:
        reason = "DESTINATION_BINDING_UNVERIFIED"
    elif not row["verified_at"] or row["accessibility"] != "VERIFIED_FOR_RESEARCH_PROFILE":
        reason = "DIRECTIONAL_TRANSFER_OR_ACCESSIBILITY_UNVERIFIED"
    return Path(row["id"], row["exit_stop"], destination,
                Walk(**egress) if egress else None, row["board_stop"], row["final_stop"],
                row["line"], row["direction"], Walk(**transfer, transfer_minimum=minimum) if transfer else None,
                reason)


def _historical(estimator, line, path, cutoff, context, departure, arrival):
    if estimator is None or cutoff < training_cutoff(estimator):
        return departure, arrival, ({"supported": False, "reason": "PROFILE_UNAVAILABLE_AT_CUTOFF"},)
    leg = dict(from_stop_id=path.board_stop, to_stop_id=path.final_stop)
    metadata = []
    endpoints = []
    for target, time in (("departure", departure), ("arrival", arrival)):
        result = _correction(estimator, target, leg, line, cutoff, time - cutoff, context, "incident_profile")
        metadata.append({key: result.get(key) for key in ("supported", "level", "reason", "event_count",
                                                         "context_used", "correction_seconds")})
        endpoints.append(time + result["correction_seconds"])
    return *endpoints, tuple(metadata)


def _connections(paths, frame, cutoff, alerts, estimator, patterns):
    connections, excluded, scoped = [], Counter(), {}
    identities = _run_index(frame)
    index = IncidentIndex(alerts)
    fresh_alerts = alerts[-1]["alerts"] if alerts and snapshot_status(alerts[-1], _iso(cutoff)) == "FRESH" else []
    for path in paths:
        matching_count = 0
        for stable_id, train in identities.items():
            if not train or train["route_id"] != path.line:
                continue
            if reason := _trip_observation_reason(train, frame, cutoff, 180):
                excluded[reason] += 1
                continue
            candidate, reason = _timing_candidate(train, {"platform_stop_ids": [path.board_stop]},
                                                  {"platform_stop_ids": [path.final_stop]}, None)
            if not candidate:
                excluded[reason] += 1
                continue
            if candidate["boarding_time_source"] != "DEPARTURE":
                excluded["TRUE_CONNECTION_DEPARTURE_REQUIRED"] += 1
                continue
            if candidate["segment_stop_ids"] not in patterns[path.line]:
                excluded["CONNECTING_SERVICE_PATTERN_UNVERIFIED"] += 1
                continue
            departure, arrival = map(_epoch, (candidate["departure_at"], candidate["arrival_at"]))
            if departure <= cutoff:
                continue
            scope = sorted(set(candidate["segment_stop_ids"]) | {stop[:-1] for stop in candidate["segment_stop_ids"]})
            candidate["segment_station_ids"] = scope
            context = _incident_context(index, cutoff, path.line, scope)
            if _no_service_conflict(fresh_alerts, candidate, cutoff) or _text_no_service_conflict(context, path.line):
                excluded["NO_SERVICE_ALERT_CONFLICT"] += 1
                continue
            adjusted_dep, adjusted_arr, metadata = _historical(estimator, path.line, path, cutoff, context,
                                                               departure, arrival)
            scoped[path.id] = context
            matching_count += 1
            connections.append(Connection(stable_id, path.board_stop, path.final_stop,
                                          path.line, path.direction, _point(departure), _point(arrival),
                                          adjusted_dep, adjusted_arr, sum(bool(m["supported"]) for m in metadata),
                                          metadata, _context_is_fresh(context), bool(context.get("incident_ids"))))
        if not matching_count:
            excluded[f"{path.id}:NO_CONNECTING_SERVICE"] += 1
    return tuple(connections), excluded, scoped


def _replay_value(value):
    return sorted(value) if isinstance(value, set) else value


def replay_remaining(payload):
    """Reconstruct a decision from the trace's minimized, normalized inputs."""
    def path(row):
        return Path(**{**row, **{key: Walk(**row[key]) if row[key] else None for key in ("transfer", "egress")}})

    hypotheses = tuple(Hypothesis(**{**row, "calls": {key: Call(**call) for key, call in row["calls"].items()},
                                     "ahead": set(row["ahead"])}) for row in payload["hypotheses"])
    connections = tuple(Connection(**{**row, "departure": Call(**row["departure"]),
                                      "arrival": Call(**row["arrival"])}) for row in payload["connections"])
    return evaluate_remaining(Evidence(**{**payload, "stay": path(payload["stay"]),
                                          "alternatives": tuple(map(path, payload["alternatives"])),
                                          "hypotheses": hypotheses, "connections": connections}))


def project_remaining(trip, inferred, snapshots, static, estimator, *, manifest=None):
    """Return private research evidence and a policy-relevant source fingerprint."""
    if manifest is None:
        manifest = json.loads(MANIFEST.read_text())
    cutoff = _epoch(inferred["decision_cutoff"])
    frames = _choose_snapshots(snapshots, cutoff)
    blockers = []
    destination = trip.get("destination_id") or ""
    segments = (trip.get("directional_segments") or {}).get(trip["reference_id"], [])
    occupied = manifest["occupied"]
    bound = bool(destination and destination in manifest["destination"]["verified_destination_ids"])
    options = [_path(row, destination, bound, static, manifest) for row in manifest["paths"]]
    stay = None
    if (len(segments) == 2 and (segments[0]["line"], segments[0]["from_stop_id"]) ==
            (occupied["line"], occupied["boarding_stop"])):
        for row, option in zip(manifest["paths"], options):
            if row["role"] == "stay" and (segments[0]["to_stop_id"], segments[1]["line"],
                                          segments[1]["from_stop_id"], segments[1]["to_stop_id"]) == (
                    option.exit_stop, option.line, option.board_stop, option.final_stop):
                stay = option
                break
    if stay is None:
        reason = "UNSUPPORTED_ADDITIONAL_TRANSFERS" if len(segments) > 2 else "CONFIRMED_STAY_SUFFIX_UNSUPPORTED"
        stay = Path("stay", "", destination, None, excluded=reason)
        blockers.append(reason)
    alternatives = tuple(option for row, option in zip(manifest["paths"], options) if row["role"] == "switch")
    context_expiry = min(trip["expires"], trip.get("evidence_expires", 0))
    if not trip.get("request") or context_expiry <= cutoff:
        blockers.append("ROUTE_CONTEXT_UNAVAILABLE")
    if inferred.get("destination_id") != destination or inferred.get("intended_route_id") != trip["reference_id"]:
        blockers.append("RIDER_ROUTE_CONTEXT_MISMATCH")
        stay = Path("stay", "", destination, None, excluded="RIDER_ROUTE_CONTEXT_MISMATCH")
    frame = frames.get(occupied["feed_id"], {})
    alerts = [s for s in snapshots if s.get("feed_id") == ALERTS_FEED_ID and _epoch(s["fetched_at"]) <= cutoff]
    alerts.sort(key=lambda row: _epoch(row["fetched_at"]))
    latest_alert = frames.get(ALERTS_FEED_ID)
    if latest_alert and latest_alert.get("status") != "AVAILABLE":
        alerts = [latest_alert]
    if not latest_alert or snapshot_status(latest_alert, _iso(cutoff)) != "FRESH":
        blockers.append("SERVICE_EVIDENCE_UNVERIFIED")
    if snapshot_status(frame, _iso(cutoff)) != "FRESH":
        blockers.append("MISSING_OR_STALE_TRAIN_FEED")
    if len(frame.get("trips", ())) > MAX_RUNS_PER_FEED or inferred.get("broad_ambiguity"):
        blockers.append("BROAD_AMBIGUITY")
    unavailable = bool({"MISSING_OR_STALE_TRAIN_FEED", "BROAD_AMBIGUITY"} & set(blockers))
    runs = {} if unavailable else _run_index(frame)
    exits = {path.exit_stop for path in (stay, *alternatives) if path.exit_stop}
    eligible_alerts = (latest_alert.get("alerts", []) if latest_alert
                       and snapshot_status(latest_alert, _iso(cutoff)) == "FRESH" else [])
    incident_index = IncidentIndex(alerts)
    hypotheses = []
    for hypothesis in inferred["plausible_trains"]:
        run = runs.get(hypothesis["canonical_id"]) if hypothesis["feed_id"] == occupied["feed_id"] else None
        reasons = []
        call_errors = {}
        calls = {}
        if (hypothesis["line"], hypothesis["direction"]) != (occupied["line"], occupied["direction"]):
            reasons.append("OCCUPIED_SERVICE_UNSUPPORTED")
        elif not run or hypothesis["feed_disappeared"] or run.get("schedule_relationship") in {"CANCELED", "DELETED"}:
            reasons.append("OCCUPIED_RUN_CONTINUITY_UNAVAILABLE")
        elif reason := _trip_observation_reason(run, frame, cutoff, 180):
            reasons.append(reason)
        else:
            live_calls = [row["stop_id"] for row in run["stop_updates"]]
            if not _monotonic_calls(run["stop_updates"]):
                reasons.append("NON_MONOTONIC_OCCUPIED_TIMELINE")
            elif _ordered_corridor_calls(live_calls, manifest["ordered_service_patterns"][occupied["line"]]):
                for stop in sorted(exits):
                    call, reason = _served_call(run, stop, cutoff)
                    if not call:
                        call_errors[stop] = reason
                        continue
                    scope_ordered = live_calls[:live_calls.index(stop) + 1]
                    stations = sorted(set(scope_ordered) | {item[:-1] for item in scope_ordered})
                    context = _incident_context(incident_index, cutoff, run["route_id"], stations)
                    candidate = dict(trip_id=run["id"], raw_trip_id=run.get("trip_id"),
                                     route_id=run["route_id"], service_date=run.get("start_date"),
                                     start_time=run.get("start_time"), segment_stop_ids=scope_ordered,
                                     segment_station_ids=stations, platform_direction=hypothesis["direction"],
                                     departure_at=_iso(cutoff), arrival_at=_iso(call.expected))
                    if (_no_service_conflict(eligible_alerts, candidate, cutoff)
                            or _text_no_service_conflict(context, run["route_id"])):
                        call_errors[stop] = "OCCUPIED_SERVICE_CONFLICT"
                    else:
                        calls[stop] = call
            else:
                reasons.append("OCCUPIED_SERVICE_PATTERN_UNVERIFIED")
        if not hypothesis.get("upper_position_established"):
            reasons.append("UPPER_POSITION_UNBOUNDED")
        ahead = {stop["stop_id"] for stop in hypothesis["reachable_stations"]
                 if hypothesis.get("upper_position_established") and stop["reachable_from_all_positions"]}
        hypotheses.append(Hypothesis(hypothesis["canonical_id"], calls, ahead, tuple(reasons),
                                     call_errors, hypothesis["feasible_stop_indices"]))
    connections, excluded, scoped = _connections(
        options, frame, cutoff, alerts, estimator, manifest["ordered_service_patterns"]
    ) if runs else ((), {}, {})
    if not scoped:
        blockers.append("SERVICE_SCOPE_UNVERIFIED")
    if len(connections) > 64:
        excluded["CONNECTING_RUN_COVERAGE_LIMIT"] = len(connections)
        blockers.append("CONNECTING_RUN_COVERAGE_LIMIT")
        connections = ()
    for flag in ("still_waiting", "missed_departure", "off_plan", "unobserved_train", "unknown"):
        if inferred.get(f"{flag}_plausible"):
            blockers.append(f"{flag.upper()}_PLAUSIBLE")
    blockers.extend(reason for reason in inferred["abstention_reasons"] if reason in {
        "HISTORICAL_SNAPSHOTS_UNAVAILABLE", "RIDER_PERMISSION_REVOKED", "ROUTE_DIVERGENCE", "WRONG_DIRECTION",
        "DELAYED_OBSERVATION_RECONSTRUCTION_ONLY", "AMBIGUOUS_TRAIN_IDENTITY_CHANGE",
    })
    rider_times = [inferred.get(key) for key in ("rider_evidence_expires_at", "boarding_evidence_expires_at")]
    rider_expiry = min(map(_epoch, rider_times)) if all(rider_times) else None
    freshness = [context_expiry]
    if frame and not unavailable:
        freshness += [_epoch(frame[key]) + 180 for key in ("fetched_at", "source_updated_at")]
    if latest_alert and snapshot_status(latest_alert, _iso(cutoff)) == "FRESH":
        freshness.append(_epoch(latest_alert["fetched_at"]) + 300)
    evidence = Evidence(cutoff, destination, stay, alternatives, tuple(hypotheses), connections, rider_expiry,
                        min(freshness), inferred["physical_occupancy_established"],
                        False,
                        "reconstruction" if inferred["is_reconstruction"] else "registered",
                        tuple(blockers), getattr(estimator, "seal", None))
    # Bound trace inputs without silently dropping plausible branches or runs.
    payload = json.loads(json.dumps(asdict(evidence), default=_replay_value))
    result = evaluate_remaining(evidence)
    manifest_summary = [
        {key: row[key] for key in ("id", "status", "verified_at", "accessibility", "published_transfer")}
        for row in manifest["paths"]
    ]
    result.update(manifest_version=manifest["version"], static_fingerprint=static.get("sha256"),
                  candidate_evidence=manifest_summary, excluded_connections=dict(excluded),
                  occupancy_evidence={key: inferred.get(key) for key in (
                      "physical_occupancy_established", "occupancy_confidence", "boarding_evidence",
                      "boarding_observed_at", "observation_received_at", "rider_observed_at",
                      "singleton_compatible_train_id", "confirmed_train_id")},
                  frames=[{key: row.get(key) for key in ("feed_id", "sha256", "source_updated_at", "fetched_at")}
                          for row in (frame, latest_alert) if row], replay_input=payload)
    relevant = [[(stop, call.expected) for stop, call in sorted(h.calls.items())] for h in hypotheses]
    relevant += [[c.id, c.departure.expected, c.arrival.expected] for c in connections]
    return result, sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()


def _monotonic_calls(updates):
    previous = None
    for call in updates:
        if call.get("schedule_relationship") in {"SKIPPED", "NO_DATA"}:
            continue
        for key in ("arrival_time", "departure_time"):
            if call.get(key) is not None:
                event = _epoch(call[key])
                if previous is not None and event < previous:
                    return False
                previous = event
    return True


def _ordered_corridor_calls(live_calls, patterns):
    for pattern in patterns:
        shared = [stop for stop in live_calls if stop in pattern]
        if len(shared) >= 2 and len(shared) == len(set(shared)) and shared == [s for s in pattern if s in shared]:
            # Include every listed call inside the corridor, so a detour cannot
            # pass by sharing two station names with the usual pattern.
            if live_calls[live_calls.index(shared[0]):live_calls.index(shared[-1]) + 1] == shared:
                return True
    return False
