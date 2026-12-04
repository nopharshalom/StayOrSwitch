"""Conservative pre-4B rider-state and train-hypothesis tracker.

Uses as-of MTA snapshots, static GTFS topology, and consented observations to
track plausible trains alongside still-waiting and off-plan hypotheses. Never
equates station proximity with platform occupancy, never eliminates hypotheses
from missing feeds alone, and separates singleton train compatibility from
confirmed physical occupancy.
"""

from __future__ import annotations

from copy import deepcopy
import math

from data.october.labels import canonical_event_trip_id

from .matching import _distance, _epoch, _family_id, _iso
from .mta import ALERTS_FEED_ID, route_feed_ids, snapshot_status

TRACKER_SCHEMA_VERSION = "rider-tracker-v2"
BROAD_AMBIGUITY_LIMIT = 6
EARLY_FORECAST_TOLERANCE_SECONDS = 300.0
LATE_FORECAST_TOLERANCE_SECONDS = 300.0
DELAYED_RECEIPT_THRESHOLD_SECONDS = 90.0
STATION_PROXIMITY_METERS = 150.0
APPROACH_CORRIDOR_METERS = 800.0
DEPARTURE_LEAVE_MIN_METERS = 400.0
LOW_ACCURACY_THRESHOLD_METERS = 350.0
DEFAULT_RIDER_TTL_SECONDS = 90.0
DEFAULT_TRAIN_MAX_AGE_SECONDS = 180.0


def _stop_coords(stop_id, stops):
    entry = stops.get(stop_id)
    if not entry:
        return None
    lat, lon = entry.get("latitude"), entry.get("longitude")
    if lat is not None and lon is not None:
        return (float(lat), float(lon))
    parent = entry.get("parent_station")
    if parent and parent in stops:
        parent_entry = stops[parent]
        if parent_entry.get("latitude") is not None and parent_entry.get("longitude") is not None:
            return (float(parent_entry["latitude"]), float(parent_entry["longitude"]))
    return None


def _family_coords(family_id, stops):
    direct = _stop_coords(family_id, stops)
    if direct is not None:
        return direct
    for sid, entry in stops.items():
        if (entry.get("parent_station") or sid) == family_id:
            pt = _stop_coords(sid, stops)
            if pt is not None:
                return pt
    return None


def _effective_radius(obs):
    acc = obs.get("horizontal_accuracy_meters")
    reduced = bool(obs.get("reduced_accuracy"))
    if acc is None or not isinstance(acc, (int, float)) or isinstance(acc, bool) or not math.isfinite(acc):
        acc = 1000.0 if reduced else 150.0
    if reduced:
        acc = max(float(acc), 1000.0)
    return max(50.0, float(acc) * 1.5 + 35.0), float(acc), reduced


def _point_of(obs):
    lat, lon = obs.get("latitude"), obs.get("longitude")
    if (isinstance(lat, (int, float)) and not isinstance(lat, bool)
            and isinstance(lon, (int, float)) and not isinstance(lon, bool)
            and math.isfinite(lat) and math.isfinite(lon)
            and -90 <= lat <= 90 and -180 <= lon <= 180):
        return (float(lat), float(lon))
    return None


def _verified_corridor(intended_segments, static_data):
    """Resolve ordered stops and verified service direction from patterns/legs."""
    stops = static_data.get("stops", {})
    patterns = static_data.get("route_patterns", {})
    if not intended_segments:
        return {"boarding_stop_id": None, "boarding_family": None,
                "alighting_stop_id": None, "alighting_family": None,
                "direction": None, "ordered_stops": [], "ordered_families": [],
                "intended_lines": set(), "feed_ids": set(), "verified_pattern": False}
    first_leg = intended_segments[0]
    b_stop = first_leg.get("from_stop_id")
    a_stop = first_leg.get("to_stop_id")
    b_fam = _family_id(b_stop, stops) if b_stop in stops else b_stop
    a_fam = _family_id(a_stop, stops) if a_stop in stops else a_stop
    intended_lines = {str(first_leg.get("line") or "").upper()}
    intended_lines.update(str(x).upper() for x in first_leg.get("route_ids", []) if x)
    intended_lines.discard("")
    feed_ids = {leg["feed_id"] for leg in intended_segments if leg.get("feed_id")}

    chosen_pattern = []
    verified_pattern = False
    for line in sorted(intended_lines):
        for pat in patterns.get(line, []):
            b_indices = [i for i, sid in enumerate(pat)
                         if sid == b_stop or (_family_id(sid, stops) if sid in stops else sid) == b_fam]
            a_indices = [i for i, sid in enumerate(pat)
                         if sid == a_stop or (_family_id(sid, stops) if sid in stops else sid) == a_fam]
            pairs = [(ib, ia) for ib in b_indices for ia in a_indices if ia > ib]
            if pairs:
                ib, ia = pairs[0]
                cand = list(pat[ib:ia + 1])
                if len(cand) > len(chosen_pattern):
                    chosen_pattern = cand
                    verified_pattern = True
    if not chosen_pattern and b_stop and a_stop:
        chosen_pattern = [b_stop, a_stop]

    ordered_families = []
    for sid in chosen_pattern:
        fam = _family_id(sid, stops) if sid in stops else sid
        if fam not in ordered_families:
            ordered_families.append(fam)

    direction = None
    if verified_pattern and b_stop and a_stop and b_stop[-1:] in {"N", "S"} and b_stop[-1:] == a_stop[-1:]:
        direction = b_stop[-1:]

    return {
        "boarding_stop_id": b_stop, "boarding_family": b_fam,
        "alighting_stop_id": a_stop, "alighting_family": a_fam,
        "direction": direction, "ordered_stops": chosen_pattern,
        "ordered_families": ordered_families,
        "intended_lines": intended_lines, "feed_ids": feed_ids,
        "verified_pattern": verified_pattern,
    }


def _train_run_identity(trip):
    """Identify a physical run conservatively; never collapse ambiguous runs."""
    feed_id = trip.get("feed_id") or ""
    start_date = trip.get("start_date") or ""
    route_id = (trip.get("route_id") or "").upper()
    raw_trip_id = trip.get("trip_id") or ""
    sched = trip.get("schedule_relationship") or "SCHEDULED"
    canon = canonical_event_trip_id(trip)
    start_time = trip.get("start_time")
    if canon and sched not in {"ADDED", "UNSCHEDULED", "DUPLICATED"}:
        return canon + "@" + (start_time or "?") + "@" + (trip.get("nyct_train_id") or "?"), bool(start_time)
    if feed_id and start_date and route_id and raw_trip_id and sched not in {"ADDED", "UNSCHEDULED", "DUPLICATED"}:
        return f"MTA_RUN:{feed_id}:{start_date}:{route_id}:{raw_trip_id}@{start_time or '?'}", bool(start_time)
    fallback_id = (trip.get("id"), trip.get("entity_id"), start_date, route_id, raw_trip_id, start_time)
    return f"UNRESOLVED:{feed_id}:{fallback_id}", False


def _snapshot_asof(snapshots, at_epoch, train_max_age_seconds):
    """Select latest snapshot per feed fetched <= at_epoch without future leakage."""
    latest = {}
    for snap in snapshots:
        fid = snap.get("feed_id")
        if not fid:
            continue
        try:
            fetched = _epoch(snap["fetched_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if fetched > at_epoch:
            continue
        prev = latest.get(fid)
        if prev is None or fetched > _epoch(prev["fetched_at"]):
            latest[fid] = snap
        elif fetched == _epoch(prev["fetched_at"]) and snap != prev:
            latest[fid] = dict(snap, status="MISSING", trips=[], alerts=[],
                               reason_codes=["AMBIGUOUS_SNAPSHOT_AT_SAME_TIME"])
    statuses = {
        fid: snapshot_status(snap, _iso(at_epoch), train_max_age_seconds=train_max_age_seconds)
        for fid, snap in latest.items()
    }
    return latest, statuses


def _extract_stop_timeline(trip, corridor, stops):
    """Build ordered stop entries and verify service direction from actual stop order."""
    b_fam = corridor["boarding_family"]
    a_fam = corridor["alighting_family"]
    updates = trip.get("stop_updates", [])
    if not updates:
        return None
    fams = [_family_id(u.get("stop_id"), stops) if u.get("stop_id") in stops else u.get("stop_id")
            for u in updates]
    b_indices = [i for i, fam in enumerate(fams) if fam == b_fam and (
        not corridor["direction"] or updates[i].get("stop_id", "").endswith(corridor["direction"]))]
    if not b_indices:
        return None
    ib = b_indices[0]
    b_update = updates[ib]
    if b_update.get("schedule_relationship") == "SKIPPED":
        return None
    corridor_set = set(corridor["ordered_families"])
    a_indices = [i for i, fam in enumerate(fams) if i > ib and fam == a_fam]
    shared_downstream = [i for i in range(ib + 1, len(fams)) if fams[i] in corridor_set]
    if not a_indices and not shared_downstream:
        return None

    # Verify stop-sequence monotonicity and exclude opposite-direction runs.
    if corridor["verified_pattern"] and len(corridor["ordered_families"]) >= 2:
        pos_map = {fam: idx for idx, fam in enumerate(corridor["ordered_families"])}
        corridor_order = [pos_map[fams[i]] for i in range(ib, len(fams)) if fams[i] in pos_map]
        if len(corridor_order) >= 2 and any(b <= a for a, b in zip(corridor_order, corridor_order[1:])):
            return None

    alighting_skipped = False
    if a_indices and updates[a_indices[0]].get("schedule_relationship") == "SKIPPED":
        alighting_skipped = True

    dep = b_update.get("departure_time") or b_update.get("arrival_time")
    if dep is not None:
        dep = float(dep)
    entries = []
    for idx in range(ib, len(updates)):
        u = updates[idx]
        sid = u.get("stop_id")
        if not sid:
            continue
        fam = _family_id(sid, stops) if sid in stops else sid
        arr = u.get("arrival_time")
        dpt = u.get("departure_time")
        entries.append({
            "stop_id": sid,
            "station_family_id": fam,
            "stop_sequence": u.get("stop_sequence"),
            "arrival_at": float(arr) if arr is not None else None,
            "departure_at": float(dpt) if dpt is not None else None,
            "schedule_relationship": u.get("schedule_relationship") or "SCHEDULED",
        })
    if not entries:
        return None
    b_sid = entries[0]["stop_id"]
    direction = None
    if corridor["verified_pattern"] and b_sid[-1:] in {"N", "S"}:
        # Direction is paired with verified ordered stops above, never bare suffix alone.
        direction = b_sid[-1:]
    return {
        "boarding_stop_id": b_sid,
        "boarding_departure_at": dep,
        "entries": entries,
        "direction": direction,
        "alighting_skipped": alighting_skipped,
    }


def _continued_timeline(trip, previous, resolved, stops):
    """Accept a shortened update only for a uniquely anchored existing run."""
    if not previous or not resolved or not previous.get("resolved_identity"):
        return None
    updates = trip.get("stop_updates", [])
    entries = previous["entries"]
    keys = [(entry["stop_id"], entry["stop_sequence"]) for entry in entries]
    new_keys = [(entry.get("stop_id"), entry.get("stop_sequence")) for entry in updates]
    sequences = [sequence for _, sequence in new_keys]
    if (len(new_keys) < 2 or any(sequence is None for sequence in sequences)
            or sorted(set(sequences)) != sequences or len(set(keys)) != len(keys)):
        return None
    anchors = [index for index in range(1, len(keys) - 1)
               if keys[index:] == new_keys[:len(keys) - index]]
    if len(anchors) != 1:
        return None
    direction = previous["direction"]
    if not direction or any(not stop or not stop.endswith(direction) for stop, _ in new_keys):
        return None
    offset = anchors[0]
    suffix = [{
        "stop_id": row["stop_id"],
        "station_family_id": _family_id(row["stop_id"], stops),
        "stop_sequence": row["stop_sequence"],
        "arrival_at": row.get("arrival_time"),
        "departure_at": row.get("departure_time"),
        "schedule_relationship": row.get("schedule_relationship") or "SCHEDULED",
    } for row in updates]
    return {
        "boarding_stop_id": previous["boarding_stop_id"],
        "boarding_departure_at": previous["boarding_departure_at"],
        "entries": [dict(entry, arrival_at=None, departure_at=None,
                         schedule_relationship="NO_DATA") for entry in entries[:offset]] + suffix,
        "direction": direction,
        "alighting_skipped": previous["alighting_skipped"],
    }


def _vehicle_for_trip(snapshot, trip):
    run_id = trip.get("id")
    for v in snapshot.get("vehicles", []):
        if run_id and v.get("trip_identity") == run_id:
            return v
    return None


def _hyp_time_at_entry(entry):
    return entry.get("arrival_at") if entry.get("arrival_at") is not None else entry.get("departure_at")


def _min_distance_to_corridor(point, families, stops):
    best = float("inf")
    best_fam = None
    for fam in families:
        coords = _family_coords(fam, stops)
        if coords is None:
            continue
        d = _distance(point, coords)
        if d < best:
            best = d
            best_fam = fam
    return best, best_fam


def _checkpoint_hypotheses_from_prev(previous_checkpoint):
    if not previous_checkpoint:
        return {}
    return deepcopy(previous_checkpoint.get("trains", {}))


def advance_tracker(
    *,
    static_data,
    snapshots,
    intended_segments,
    observations,
    cutoff,
    route_context,
    previous_checkpoint=None,
    reconstruction=False,
):
    """Deterministically infer rider state and plausible train hypotheses as of cutoff.

    When ``reconstruction=False``, only observations with ``received_at <= cutoff``
    enter the live inference; observations captured earlier but received after
    previous cutoffs are marked delayed and never retroactively authorize advice.
    """
    cutoff = _epoch(cutoff)
    # Reconstruct explicitly from the supplied archive. Live checkpoints
    # cannot seed an earlier decision or a different route.
    if reconstruction:
        previous_checkpoint = None
    if previous_checkpoint and (
        previous_checkpoint.get("schema_version") != TRACKER_SCHEMA_VERSION
        or previous_checkpoint.get("route_version") != route_context.get("route_version", 1)
        or previous_checkpoint.get("last_live_cutoff", cutoff) > cutoff
    ):
        previous_checkpoint = None
    stops = static_data.get("stops", {})
    corridor = _verified_corridor(intended_segments, static_data)
    ttl = float(route_context.get("rider_evidence_ttl_seconds", DEFAULT_RIDER_TTL_SECONDS))
    train_max_age = float(route_context.get("train_max_age_seconds", DEFAULT_TRAIN_MAX_AGE_SECONDS))
    last_live_cutoff = previous_checkpoint.get("last_live_cutoff") if previous_checkpoint else None
    expected_version = int(route_context.get("route_version", 1))

    normalized_obs = []
    delayed_count = 0
    mismatched_version = False
    processed_obs_ids = set(previous_checkpoint.get("processed_event_ids", [])) if previous_checkpoint else set()
    processed_now = set()
    for idx, raw in enumerate(observations or []):
        eid = str(raw.get("event_id") or f"idx:{idx}")
        if eid in processed_obs_ids or eid in processed_now:
            continue
        if raw.get("route_version") is not None and int(raw["route_version"]) != expected_version:
            mismatched_version = True
            continue
        obs_at = _epoch(raw["observed_at"]) if raw.get("observed_at") is not None else cutoff
        rec_at = _epoch(raw["received_at"]) if raw.get("received_at") is not None else obs_at
        if obs_at > cutoff or (not reconstruction and rec_at > cutoff):
            continue
        processed_now.add(eid)
        is_delayed = (rec_at - obs_at > DELAYED_RECEIPT_THRESHOLD_SECONDS) or (
            last_live_cutoff is not None and obs_at <= last_live_cutoff and rec_at > last_live_cutoff
        )
        if is_delayed:
            delayed_count += 1
        if is_delayed and not reconstruction and not raw.get("permission_revoked"):
            continue
        normalized_obs.append(dict(raw, observed_at=obs_at, received_at=rec_at,
                                   _order=idx, _delayed=is_delayed))
    normalized_obs.sort(key=lambda o: (o["observed_at"], str(o.get("event_id") or o["_order"])))

    trains = _checkpoint_hypotheses_from_prev(previous_checkpoint)
    upcoming = deepcopy(previous_checkpoint.get("upcoming", {})) if previous_checkpoint else {}
    still_waiting = previous_checkpoint.get("still_waiting_plausible", True) if previous_checkpoint else True
    missed_departure = previous_checkpoint.get("missed_departure_plausible", False) if previous_checkpoint else False
    off_plan = previous_checkpoint.get("off_plan_plausible", True) if previous_checkpoint else True
    unobserved_train = previous_checkpoint.get("unobserved_train_plausible", False) if previous_checkpoint else False
    rider_confirmed_boarded = previous_checkpoint.get("rider_confirmed_boarded", False) if previous_checkpoint else False
    confirmed_line = previous_checkpoint.get("confirmed_line") if previous_checkpoint else None
    confirmed_dir = previous_checkpoint.get("confirmed_direction") if previous_checkpoint else None
    platform_verified = previous_checkpoint.get("platform_verified", False) if previous_checkpoint else False
    permission_revoked = bool(route_context.get("permission_revoked") or any(
        obs.get("permission_revoked") for obs in normalized_obs
    ) or (previous_checkpoint or {}).get("permission_revoked"))
    coverage_gap = previous_checkpoint.get("coverage_gap", False) if previous_checkpoint else False
    origin_station_reached_at = previous_checkpoint.get("origin_station_reached_at") if previous_checkpoint else (
        _epoch(route_context["origin_observed_at"]) if route_context.get("origin_observed_at") is not None else None
    )
    boarding_evidence = previous_checkpoint.get("boarding_evidence", "NONE") if previous_checkpoint else "NONE"
    abstentions = set(previous_checkpoint.get("abstention_reasons", [])) if previous_checkpoint else set()
    if mismatched_version:
        abstentions.add("ROUTE_VERSION_MISMATCH_OBSERVATION_IGNORED")
    if delayed_count and not reconstruction:
        abstentions.add("DELAYED_OBSERVATION_RECONSTRUCTION_ONLY")
    if (previous_checkpoint and not snapshots) or route_context.get("history_lost"):
        abstentions.add("HISTORICAL_SNAPSHOTS_UNAVAILABLE")

    b_fam = corridor["boarding_family"]
    b_coords = _family_coords(b_fam, stops) if b_fam else None
    a_fam = corridor["alighting_family"]
    a_coords = _family_coords(a_fam, stops) if a_fam else None
    has_transfer = len(intended_segments) >= 2
    latest_rec_at = max(
        (timestamp for timestamp in ((previous_checkpoint or {}).get("last_received_at"),
                                     *(o["received_at"] for o in normalized_obs)) if timestamp is not None),
        default=None,
    )
    last_accurate_obs_at = (previous_checkpoint or {}).get("last_accurate_obs_at")
    latest_obs_at = (previous_checkpoint or {}).get("last_observed_at")
    last_confirmation_at = (previous_checkpoint or {}).get("last_confirmation_at")
    distinct_corridor_fixes = list(previous_checkpoint.get("distinct_corridor_fixes", [])) if previous_checkpoint else []
    last_corridor_idx = previous_checkpoint.get("last_corridor_idx") if previous_checkpoint else None
    wrong_direction_seen = previous_checkpoint.get("wrong_direction_seen", False) if previous_checkpoint else False
    diverged_seen = previous_checkpoint.get("diverged_seen", False) if previous_checkpoint else False
    near_station_seen = previous_checkpoint.get("near_station_seen", False) if previous_checkpoint else False
    approaching_seen = previous_checkpoint.get("approaching_seen", False) if previous_checkpoint else False
    approaching_transfer_seen = previous_checkpoint.get("approaching_transfer_seen", False) if previous_checkpoint else False
    transferring_seen = previous_checkpoint.get("transferring_seen", False) if previous_checkpoint else False
    transit_source_at = None
    transit_fetched_at = None
    transit_expires_at = None

    snap_points = []
    origin_at = route_context.get("origin_observed_at")
    floor = last_live_cutoff if last_live_cutoff is not None else _epoch(origin_at) if origin_at is not None else None
    for snap in snapshots or []:
        if snap.get("kind") != "train":
            continue
        try:
            fa = _epoch(snap["fetched_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if fa <= cutoff and (floor is None or fa > floor):
            snap_points.append(fa)
    eval_points = sorted({*(o["observed_at"] for o in normalized_obs), *snap_points, cutoff})

    obs_cursor = 0
    for step_t in eval_points:
        step_obs = []
        while obs_cursor < len(normalized_obs) and normalized_obs[obs_cursor]["observed_at"] <= step_t:
            o = normalized_obs[obs_cursor]
            obs_cursor += 1
            eid = str(o.get("event_id") or f"idx:{o['_order']}")
            if eid in processed_obs_ids:
                continue
            processed_obs_ids.add(eid)
            step_obs.append(o)

        latest_feeds, feed_states = _snapshot_asof(snapshots, step_t, train_max_age)
        relevant_feeds = set(corridor["feed_ids"])
        relevant_feeds.update(route_feed_ids(route_context.get("watch_lines", [])))
        relevant_feeds.add(ALERTS_FEED_ID)

        if step_t == cutoff:
            abstentions.difference_update({"STALE_TRAIN_FEED", "MISSING_TRAIN_FEED"})
        for fid in sorted(relevant_feeds - {ALERTS_FEED_ID}):
            st = feed_states.get(fid, "MISSING")
            snap = latest_feeds.get(fid)
            if step_t == cutoff and st == "FRESH" and snap and snap.get("source_updated_at"):
                su = _epoch(snap["source_updated_at"])
                transit_source_at = min(transit_source_at, su) if transit_source_at is not None else su
            if step_t == cutoff and st == "FRESH" and snap and snap.get("fetched_at"):
                fa = _epoch(snap["fetched_at"])
                transit_fetched_at = min(transit_fetched_at, fa) if transit_fetched_at is not None else fa
                transit_expires_at = min(transit_source_at, transit_fetched_at) + train_max_age
            if st != "FRESH":
                unobserved_train = True
                if step_t == cutoff:
                    abstentions.add("STALE_TRAIN_FEED" if st == "STALE" else "MISSING_TRAIN_FEED")

        seen_in_step = set()
        for fid, snap in latest_feeds.items():
            if snap.get("kind") != "train" or feed_states.get(fid) != "FRESH":
                continue
            for trip in snap.get("trips", []):
                if trip.get("schedule_relationship") in {"CANCELED", "DELETED"}:
                    run_key, _ = _train_run_identity(trip)
                    upcoming.pop(run_key, None)
                    # An already plausible run can disappear or be cancelled
                    # while occupied. A cancelled update cannot add a new run.
                    continue
                run_key, resolved_id = _train_run_identity(trip)
                existing = trains.get(run_key)
                timeline = (_extract_stop_timeline(trip, corridor, stops)
                            or _continued_timeline(trip, existing, resolved_id, stops))
                if timeline is None:
                    continue
                if corridor["direction"] and timeline["direction"] and timeline["direction"] != corridor["direction"]:
                    continue
                dep_at = timeline["boarding_departure_at"]
                earliest_reach = origin_station_reached_at if origin_station_reached_at is not None else (
                    _epoch(route_context["origin_observed_at"]) if route_context.get("origin_observed_at") is not None else step_t - 600.0
                )
                if dep_at is not None and dep_at < earliest_reach - EARLY_FORECAST_TOLERANCE_SECONDS:
                    # A prediction alone cannot prove the train departed.
                    missed_departure = True

                route_code = (trip.get("route_id") or "").upper()
                on_intended = route_code in corridor["intended_lines"]
                veh = _vehicle_for_trip(snap, trip)

                peers = (*trains.values(), *upcoming.values())
                if any(peer["raw_trip_id"] == trip.get("trip_id") and peer["line"] == route_code
                       and peer["start_date"] == trip.get("start_date")
                       and peer["canonical_id"] != run_key for peer in peers):
                    abstentions.add("AMBIGUOUS_TRAIN_IDENTITY_CHANGE")
                min_idx, max_idx = 0, len(timeline["entries"]) - 1
                vehicle_time = veh.get("timestamp") if veh else None
                if vehicle_time is None or not step_t - train_max_age <= vehicle_time <= step_t:
                    veh = None
                if veh and veh.get("stop_id"):
                    sequences = [i for i, entry in enumerate(timeline["entries"])
                                 if entry["stop_id"] == veh["stop_id"] and (
                                     veh.get("current_stop_sequence") is None
                                     or entry["stop_sequence"] == veh["current_stop_sequence"])]
                    if len(sequences) == 1:
                        min_idx = max(0, sequences[0] - (veh.get("current_status") != "STOPPED_AT"))
                hyp_record = {
                    "canonical_id": run_key,
                    "trip_id": trip.get("id"),
                    "raw_trip_id": trip.get("trip_id"),
                    "feed_id": fid,
                    "line": route_code,
                    "start_date": trip.get("start_date"),
                    "start_time": trip.get("start_time"),
                    "direction": timeline["direction"],
                    "on_intended_route": on_intended,
                    "shared_track_alternative": not on_intended,
                    "resolved_identity": resolved_id,
                    "boarding_stop_id": timeline["boarding_stop_id"],
                    "boarding_departure_at": dep_at,
                    "entries": timeline["entries"],
                    "feasible_stop_indices": [min_idx, max(min_idx, max_idx)],
                    "last_mta_seen_at": _epoch(snap["fetched_at"]),
                    "feed_disappeared": False,
                    "alighting_skipped": timeline["alighting_skipped"],
                    "vehicle_stop_id": veh.get("stop_id") if veh else (existing.get("vehicle_stop_id") if existing else None),
                    "vehicle_observed_at": veh.get("timestamp") if veh else (existing.get("vehicle_observed_at") if existing else None),
                    "eliminated_reason": existing.get("eliminated_reason") if existing else (
                        "CONTRADICTED_BY_RIDER_LINE" if rider_confirmed_boarded and route_code != confirmed_line
                        else "CONTRADICTED_BY_RIDER_DIRECTION" if rider_confirmed_boarded and confirmed_dir
                        and timeline["direction"] and timeline["direction"] != confirmed_dir else None
                    ),
                    "_source_at": _epoch(snap["source_updated_at"]) if snap.get("source_updated_at") else step_t,
                }
                if not resolved_id:
                    abstentions.add("UNRESOLVED_TRAIN_IDENTITY")
                if dep_at is not None and dep_at > step_t + 15.0 and run_key not in trains:
                    upcoming[run_key] = hyp_record
                else:
                    upcoming.pop(run_key, None)
                    seen_in_step.add(run_key)
                    trains[run_key] = hyp_record

        # Activate previously observed fresh candidates once their departure window opens.
        for run_key in list(upcoming):
            cand = upcoming[run_key]
            dep_at = cand.get("boarding_departure_at")
            if dep_at is None or dep_at <= step_t + 15.0:
                upcoming.pop(run_key)
                src_at = cand.get("_source_at", step_t)
                if dep_at is None or (dep_at - src_at) <= train_max_age + 60.0:
                    if run_key not in trains:
                        cand["feed_disappeared"] = run_key not in seen_in_step
                        trains[run_key] = cand

        for run_key, hyp in trains.items():
            if hyp.get("eliminated_reason") is None and run_key not in seen_in_step:
                hyp["feed_disappeared"] = True

        for obs in step_obs:
            if permission_revoked:
                abstentions.add("RIDER_PERMISSION_REVOKED")
                break
            if obs.get("buffer_overflow") or obs.get("coverage_gap"):
                coverage_gap = True
                abstentions.add("OBSERVATION_BUFFER_GAP")
            if obs.get("permission_revoked"):
                permission_revoked = True
                abstentions.add("RIDER_PERMISSION_REVOKED")
                continue

            source = obs.get("source") or "IOS_BACKGROUND_LOCATION"
            if obs.get("state") == "WAITING" and obs.get("platform_stop_id"):
                if obs["platform_stop_id"] == corridor["boarding_stop_id"] and corridor["direction"]:
                    latest_obs_at = obs["observed_at"]
                    platform_verified = True
                    origin_station_reached_at = origin_station_reached_at or obs["observed_at"]
                    if boarding_evidence in {"NONE", "STATION_PROXIMITY_ONLY"}:
                        boarding_evidence = "PLATFORM_REPORTED"

            if source == "RIDER_CONFIRMATION":
                if obs.get("confirmation_declined"):
                    abstentions.add("RIDER_DECLINED_CONFIRMATION")
                    continue
                if obs.get("reported_line"):
                    latest_obs_at = last_confirmation_at = obs["observed_at"]
                    rider_confirmed_boarded = True
                    confirmed_line = obs["reported_line"].upper()
                    confirmed_dir = obs.get("reported_direction") or confirmed_dir
                    still_waiting = False
                    boarding_evidence = "RIDER_BOARDED_CONFIRMATION"
                    for hyp in trains.values():
                        if hyp.get("eliminated_reason"):
                            continue
                        if hyp["line"] != confirmed_line:
                            hyp["eliminated_reason"] = "CONTRADICTED_BY_RIDER_LINE"
                        elif confirmed_dir and hyp.get("direction") and hyp["direction"] != confirmed_dir:
                            hyp["eliminated_reason"] = "CONTRADICTED_BY_RIDER_DIRECTION"
                    continue

            pt = _point_of(obs)
            if pt is None:
                continue
            radius, acc, reduced = _effective_radius(obs)
            low_accuracy = reduced or acc > LOW_ACCURACY_THRESHOLD_METERS
            if low_accuracy:
                abstentions.add("LOW_ACCURACY_ABSTAIN")
            else:
                latest_obs_at = last_accurate_obs_at = obs["observed_at"]

            if b_coords is not None:
                dist_b = _distance(pt, b_coords)
                if not low_accuracy and dist_b <= STATION_PROXIMITY_METERS + acc:
                    if last_corridor_idx is not None and last_corridor_idx > 0 and distinct_corridor_fixes:
                        prev_fam = distinct_corridor_fixes[-1]
                        prev_coords = _family_coords(prev_fam, stops)
                        if prev_coords is not None and _distance(pt, prev_coords) > 500.0:
                            wrong_direction_seen = True
                            for hyp in trains.values():
                                if not hyp.get("eliminated_reason"):
                                    hyp["eliminated_reason"] = "WRONG_DIRECTION"
                            continue
                    near_station_seen = True
                    if origin_station_reached_at is None:
                        origin_station_reached_at = obs["observed_at"]
                    if boarding_evidence == "NONE":
                        boarding_evidence = "STATION_PROXIMITY_ONLY"
                    for hyp in trains.values():
                        if hyp.get("eliminated_reason"):
                            continue
                        veh_obs = hyp.get("vehicle_observed_at")
                        dep_t = hyp.get("boarding_departure_at")
                        if (hyp.get("vehicle_stop_id") and veh_obs is not None
                                and _family_id(hyp["vehicle_stop_id"], stops) != b_fam
                                and obs["observed_at"] - train_max_age <= veh_obs <= obs["observed_at"] - 120.0
                                and dep_t is not None and dep_t <= obs["observed_at"] - 240.0):
                            hyp["eliminated_reason"] = "RIDER_STILL_AT_STATION_AFTER_TRAIN_LEFT"
                            missed_departure = True
                    continue

            corridor_dist, nearest_fam = _min_distance_to_corridor(pt, corridor["ordered_families"], stops)
            if not low_accuracy and b_coords is not None:
                dist_from_board = _distance(pt, b_coords)
                if dist_from_board >= max(DEPARTURE_LEAVE_MIN_METERS, radius + 200.0) and corridor_dist <= radius + 300.0:
                    still_waiting = False
                    if nearest_fam in corridor["ordered_families"]:
                        c_idx = corridor["ordered_families"].index(nearest_fam)
                        if last_corridor_idx is not None and c_idx < last_corridor_idx and dist_from_board > 500.0:
                            wrong_direction_seen = True
                        last_corridor_idx = c_idx if last_corridor_idx is None else max(last_corridor_idx, c_idx)
                        if nearest_fam != b_fam and nearest_fam not in distinct_corridor_fixes:
                            distinct_corridor_fixes.append(nearest_fam)
                elif corridor_dist <= APPROACH_CORRIDOR_METERS and dist_from_board < DEPARTURE_LEAVE_MIN_METERS:
                    approaching_seen = True
                elif corridor_dist > max(700.0, radius + 450.0):
                    diverged_seen = True
                if has_transfer and a_coords is not None and len(distinct_corridor_fixes) >= 1:
                    dist_transfer = _distance(pt, a_coords)
                    if dist_transfer <= STATION_PROXIMITY_METERS + acc:
                        approaching_transfer_seen = True
                    elif dist_transfer <= 350.0 + acc:
                        approaching_transfer_seen = True

            if not low_accuracy:
                for hyp in trains.values():
                    if hyp.get("eliminated_reason"):
                        continue
                    if wrong_direction_seen:
                        hyp["eliminated_reason"] = "WRONG_DIRECTION"
                        continue
                    if diverged_seen:
                        hyp["eliminated_reason"] = "OFF_CORRIDOR_OBSERVATION"
                        continue
    if permission_revoked:
        abstentions.add("RIDER_PERMISSION_REVOKED")
    surviving = [h for h in trains.values() if not h.get("eliminated_reason")]
    if wrong_direction_seen:
        abstentions.add("WRONG_DIRECTION")
    if diverged_seen:
        abstentions.add("ROUTE_DIVERGENCE")
    if missed_departure and not surviving:
        abstentions.add("MISSED_DEPARTURE")

    singleton_id = surviving[0]["canonical_id"] if len(surviving) == 1 else None
    rider_fresh = latest_obs_at is not None and (cutoff - latest_obs_at) < ttl
    # A rider report can establish boarding at the line level, but neither a
    # report nor street-level fixes identify which physical train they occupy.
    occupancy_confirmed = bool(rider_confirmed_boarded and last_confirmation_at is not None
                               and cutoff - last_confirmation_at < ttl
                               and not (permission_revoked or wrong_direction_seen or diverged_seen))
    confirmed_train_id = None

    if singleton_id is not None and not occupancy_confirmed:
        abstentions.add("SINGLETON_COMPATIBLE_OCCUPANCY_UNCONFIRMED")
        if off_plan:
            abstentions.add("OFF_PLAN_REMAINS_PLAUSIBLE")
    if len(surviving) > 1:
        abstentions.add("MULTIPLE_COMPATIBLE_TRAINS")
    if len(surviving) > BROAD_AMBIGUITY_LIMIT:
        abstentions.add("BROAD_AMBIGUITY_ABSTAIN")

    if latest_obs_at is not None and not rider_fresh:
        abstentions.add("RIDER_EVIDENCE_EXPIRED")

    if permission_revoked:
        rider_phase = "UNKNOWN"
        physical_state = "UNKNOWN_OR_DIVERGED"
        occupancy_confidence = "NONE"
    elif not rider_fresh and latest_obs_at is not None:
        rider_phase = "BOARDING_UNCERTAIN" if surviving else "UNKNOWN"
        physical_state = "BOARDING_UNCERTAIN" if surviving else "UNKNOWN_OR_DIVERGED"
        occupancy_confidence = "AMBIGUOUS" if surviving else "NONE"
    elif wrong_direction_seen or diverged_seen:
        rider_phase = "DIVERGED"
        physical_state = "UNKNOWN_OR_DIVERGED"
        occupancy_confidence = "OFF_PLAN"
    elif has_transfer and transferring_seen and (occupancy_confirmed or len(distinct_corridor_fixes) >= 1):
        rider_phase = "TRANSFERRING"
        physical_state = "TRANSFERRING"
        occupancy_confidence = "RIDER_REPORTED" if occupancy_confirmed else "AMBIGUOUS"
    elif has_transfer and approaching_transfer_seen and occupancy_confirmed:
        rider_phase = "APPROACHING_TRANSFER"
        physical_state = "APPROACHING_TRANSFER"
        occupancy_confidence = "RIDER_REPORTED" if occupancy_confirmed else "AMBIGUOUS"
    elif occupancy_confirmed:
        rider_phase = "RIDING"
        physical_state = "RIDING_CONFIRMED"
        occupancy_confidence = "RIDER_REPORTED"
    elif len(distinct_corridor_fixes) >= 1 or rider_confirmed_boarded:
        rider_phase = "POSSIBLY_RIDING"
        physical_state = "POSSIBLY_RIDING"
        occupancy_confidence = "AMBIGUOUS"
    elif platform_verified and not surviving and still_waiting and rider_fresh:
        rider_phase = "WAITING"
        physical_state = "WAITING_PLATFORM"
        occupancy_confidence = "NONE"
    elif surviving or (near_station_seen and not rider_fresh):
        rider_phase = "BOARDING_UNCERTAIN"
        physical_state = "BOARDING_UNCERTAIN"
        occupancy_confidence = "AMBIGUOUS" if surviving else "NONE"
    elif near_station_seen and rider_fresh:
        rider_phase = "NEAR_STATION"
        physical_state = "POSSIBLY_INSIDE_STATION"
        occupancy_confidence = "NONE"
    elif approaching_seen and rider_fresh:
        rider_phase = "APPROACHING_STATION"
        physical_state = "APPROACHING_STATION"
        occupancy_confidence = "NONE"
    elif rider_fresh and latest_obs_at == route_context.get("origin_observed_at"):
        rider_phase = "AT_ORIGIN"
        physical_state = "CONFIRMED_ORIGIN"
        occupancy_confidence = "NONE"
    else:
        rider_phase = "UNKNOWN"
        physical_state = "UNKNOWN_OR_DIVERGED"
        occupancy_confidence = "NONE"

    train_summaries = []
    station_hyp_times = {}
    for hyp in sorted(surviving if not permission_revoked else [], key=lambda item: (item.get("boarding_departure_at") or float("inf"), item["canonical_id"])):
        low, high = hyp["feasible_stop_indices"]
        entries = hyp["entries"]
        reachable = []
        for idx in range(low, len(entries)):
            entry = entries[idx]
            if entry["schedule_relationship"] in {"SKIPPED", "NO_DATA"}:
                continue
            t_exp = _hyp_time_at_entry(entry)
            if hyp.get("feed_disappeared") or t_exp is not None and t_exp + LATE_FORECAST_TOLERANCE_SECONDS < cutoff:
                t_exp = None
            min_t = t_exp - EARLY_FORECAST_TOLERANCE_SECONDS if t_exp is not None else None
            max_t = (t_exp + LATE_FORECAST_TOLERANCE_SECONDS + (180.0 if hyp.get("feed_disappeared") else 0.0)
                     if t_exp is not None else None)
            reachable.append({
                "stop_id": entry["stop_id"],
                "station_family_id": entry["station_family_id"],
                "min_arrival_at": _iso(min_t) if min_t is not None else None,
                "max_arrival_at": _iso(max_t) if max_t is not None else None,
                "timing_known": t_exp is not None and not hyp.get("feed_disappeared"),
                "reachable_from_all_positions": idx > high and t_exp is not None
                and min_t > cutoff,
            })
            fam = entry["station_family_id"]
            rec = station_hyp_times.setdefault(fam, {"stop_id": entry["stop_id"], "mins": [], "maxs": [], "hyps": set(), "known": True})
            rec["hyps"].add(hyp["canonical_id"])
            if min_t is not None and max_t is not None and not hyp.get("feed_disappeared"):
                rec["mins"].append(min_t)
                rec["maxs"].append(max_t)
            else:
                rec["known"] = False
        final_call = reachable[-1] if reachable and reachable[-1]["stop_id"] == entries[-1]["stop_id"] else None
        train_summaries.append({
            "canonical_id": hyp["canonical_id"],
            "trip_id": hyp.get("trip_id"),
            "feed_id": hyp["feed_id"],
            "line": hyp["line"],
            "direction": hyp.get("direction"),
            "on_intended_route": hyp["on_intended_route"],
            "shared_track_alternative": hyp["shared_track_alternative"],
            "boarding_stop_id": hyp["boarding_stop_id"],
            "feasible_stop_indices": [low, high],
            "ordered_stops": [e["stop_id"] for e in entries],
            "reachable_stations": reachable,
            "earliest_arrival_at": final_call["min_arrival_at"] if final_call else None,
            "latest_arrival_at": final_call["max_arrival_at"] if final_call else None,
            "source_updated_at": _iso(hyp["_source_at"]),
            "acquired_at": _iso(hyp["last_mta_seen_at"]),
            "upper_position_established": False,
            "vehicle_observed_at": _iso(hyp["vehicle_observed_at"]) if hyp.get("vehicle_observed_at") is not None else None,
            "timing_bounded": bool(final_call and final_call["timing_known"]),
            "feed_disappeared": hyp.get("feed_disappeared", False),
            "alighting_skipped": hyp.get("alighting_skipped", False),
        })

    by_some, by_all = [], []
    total_trains = len(train_summaries)
    for fam in corridor["ordered_families"] + [f for f in station_hyp_times if f not in corridor["ordered_families"]]:
        rec = station_hyp_times.get(fam)
        if not rec:
            continue
        item = {
            "stop_id": rec["stop_id"],
            "station_family_id": fam,
            "min_arrival_at": _iso(min(rec["mins"])) if rec["mins"] and len(rec["mins"]) == len(rec["hyps"]) else None,
            "max_arrival_at": _iso(max(rec["maxs"])) if rec["maxs"] and len(rec["maxs"]) == len(rec["hyps"]) else None,
            "timing_known": rec["known"] and bool(rec["mins"]),
            "supporting_hypothesis_ids": sorted(rec["hyps"]),
        }
        by_some.append(item)
        if (total_trains > 0 and len(rec["hyps"]) == total_trains
                and not (still_waiting or unobserved_train or missed_departure or off_plan)
                and all(any(st["station_family_id"] == fam and st["reachable_from_all_positions"]
                            for st in train["reachable_stations"]) for train in train_summaries)):
            by_all.append(item)

    evidence_quality = (
        "REVOKED" if permission_revoked else
        "DEGRADED" if ("LOW_ACCURACY_ABSTAIN" in abstentions or "STALE_TRAIN_FEED" in abstentions or "MISSING_TRAIN_FEED" in abstentions or coverage_gap) else
        "CONFIRMED" if occupancy_confirmed else
        "PARTIAL"
    )
    inferred_state = {
        "schema_version": TRACKER_SCHEMA_VERSION,
        "physical_state": physical_state,
        "rider_phase": rider_phase,
        "occupancy_confidence": occupancy_confidence,
        "boarding_evidence": boarding_evidence,
        "physical_occupancy_established": occupancy_confirmed,
        "singleton_compatible_train_id": None if permission_revoked else singleton_id,
        "confirmed_train_id": confirmed_train_id,
        "plausible_trains": train_summaries,
        "still_waiting_plausible": still_waiting,
        "missed_departure_plausible": missed_departure,
        "off_plan_plausible": off_plan,
        "unobserved_train_plausible": unobserved_train,
        "unknown_plausible": off_plan or permission_revoked or not rider_fresh,
        "direction": corridor["direction"],
        "service_pattern_stops": corridor["ordered_stops"],
        "stations_reachable_by_some": by_some,
        "stations_reachable_by_all": by_all,
        "rider_observed_at": _iso(latest_obs_at) if latest_obs_at is not None else None,
        "observation_received_at": _iso(latest_rec_at) if latest_rec_at is not None else None,
        "transit_source_at": _iso(transit_source_at) if transit_source_at is not None else None,
        "transit_fetched_at": _iso(transit_fetched_at) if transit_fetched_at is not None else None,
        "decision_cutoff": _iso(cutoff),
        "reconstruction_cutoff": _iso(cutoff) if reconstruction else None,
        "is_reconstruction": reconstruction,
        "delayed_observation_count": delayed_count,
        "retroactive_advice_blocked": bool(reconstruction or delayed_count > 0),
        "boarding_observed_at": _iso(last_confirmation_at) if last_confirmation_at is not None else None,
        "boarding_evidence_expires_at": _iso(last_confirmation_at + ttl) if last_confirmation_at is not None else None,
        "rider_evidence_expires_at": _iso(latest_obs_at + ttl) if latest_obs_at is not None else None,
        "transit_evidence_expires_at": _iso(transit_expires_at) if transit_expires_at is not None and not ({"STALE_TRAIN_FEED", "MISSING_TRAIN_FEED"} & abstentions) else None,
        "destination_id": route_context.get("destination_id") or "",
        "intended_route_id": route_context.get("intended_route_id") or "",
        "route_version": expected_version,
        "observation_revision": int(route_context.get("observation_revision", 0)),
        "broad_ambiguity": len(train_summaries) > BROAD_AMBIGUITY_LIMIT,
        "evidence_quality": evidence_quality,
        "abstention_reasons": sorted(abstentions),
    }

    checkpoint = {
        "schema_version": TRACKER_SCHEMA_VERSION,
        "route_version": expected_version,
        "last_confirmation_at": last_confirmation_at,
        "trains": trains,
        "upcoming": upcoming,
        "still_waiting_plausible": still_waiting,
        "missed_departure_plausible": missed_departure,
        "off_plan_plausible": off_plan,
        "unobserved_train_plausible": unobserved_train,
        "rider_confirmed_boarded": rider_confirmed_boarded,
        "confirmed_line": confirmed_line,
        "confirmed_direction": confirmed_dir,
        "platform_verified": platform_verified,
        "permission_revoked": permission_revoked,
        "coverage_gap": coverage_gap,
        "origin_station_reached_at": origin_station_reached_at,
        "boarding_evidence": boarding_evidence,
        "abstention_reasons": sorted(abstentions),
        "last_observed_at": latest_obs_at,
        "last_received_at": latest_rec_at,
        "last_accurate_obs_at": last_accurate_obs_at,
        "distinct_corridor_fixes": distinct_corridor_fixes,
        "last_corridor_idx": last_corridor_idx,
        "wrong_direction_seen": wrong_direction_seen,
        "diverged_seen": diverged_seen,
        "near_station_seen": near_station_seen,
        "approaching_seen": approaching_seen,
        "approaching_transfer_seen": approaching_transfer_seen,
        "transferring_seen": transferring_seen,
        "processed_event_ids": sorted(processed_obs_ids | processed_now),
        "last_live_cutoff": cutoff if not reconstruction else last_live_cutoff,
    }
    return inferred_state, checkpoint
