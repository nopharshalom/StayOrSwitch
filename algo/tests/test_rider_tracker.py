"""Deterministic offline acceptance tests for the Milestone 4A rider tracker.

All coordinates, train trajectories, and observations in this module are
synthetic fixtures constructed to validate state transitions, causality,
and conservative ambiguity retention; they are not physical NYC subway rides.
"""

from datetime import datetime, timezone
import unittest

from stayorswitch.matching import _iso
from stayorswitch.rider_tracker import advance_tracker

T0 = datetime(2026, 11, 18, 13, 0, 0, tzinfo=timezone.utc).timestamp()


def synthetic_corridor():
    """Synthetic linear corridor S0 -> S1 (local) -> S2 -> S3 (local) -> S4."""
    coords = {
        "S0": (40.7500, -73.9400),
        "S1": (40.7540, -73.9400),  # ~445m north
        "S2": (40.7580, -73.9400),  # ~890m north
        "S3": (40.7620, -73.9400),  # ~1335m north
        "S4": (40.7660, -73.9400),  # ~1780m north
        "OFF": (40.7580, -73.9200),  # ~1.6km east off corridor
    }
    stops = {}
    for code, (lat, lon) in coords.items():
        stops[code] = {"id": code, "name": f"Station {code}", "latitude": lat,
                       "longitude": lon, "parent_station": None, "location_type": 1}
        for suffix in ("N", "S"):
            stops[code + suffix] = {
                "id": code + suffix, "name": f"Station {code}", "latitude": lat,
                "longitude": lon, "parent_station": code, "location_type": 0,
            }
    return {
        "stops": stops,
        "routes": {
            "N": {"short_name": "N"}, "W": {"short_name": "W"},
            "NX": {"short_name": "NX"}, "7": {"short_name": "7"},
        },
        "route_patterns": {
            "N": [["S0N", "S1N", "S2N", "S3N", "S4N"], ["S4S", "S3S", "S2S", "S1S", "S0S"]],
            "W": [["S0N", "S1N", "S2N", "S3N", "S4N"]],
            "NX": [["S0N", "S2N", "S4N"]],
            "7": [["S4N", "S5N"]],
        },
    }


def make_trip(raw_id, route_id, dep_offset, stop_offsets, *, feed_id="nqrw",
              start_date="20261118", start_time="08:00:00",
              schedule="SCHEDULED", skipped=()):
    trip_id = f"MTA:{feed_id}:{start_date}:{route_id}:{raw_id}:{start_time}"
    updates = []
    for seq, (sid, off) in enumerate(stop_offsets, 1):
        updates.append({
            "stop_id": sid,
            "stop_sequence": seq,
            "arrival_time": T0 + off,
            "departure_time": T0 + off + (15 if seq == 1 else 0),
            "schedule_relationship": "SKIPPED" if sid in skipped else "SCHEDULED",
        })
    return {
        "id": trip_id,
        "feed_id": feed_id,
        "route_id": route_id,
        "trip_id": raw_id,
        "start_date": start_date,
        "start_time": start_time,
        "schedule_relationship": schedule,
        "timestamp": T0 + dep_offset - 60,
        "stop_updates": updates,
    }


def train_snapshot(trips, at_offset, *, feed_id="nqrw", vehicles=(), status="AVAILABLE"):
    return {
        "feed_id": feed_id,
        "kind": "train",
        "status": status,
        "source_updated_at": _iso(T0 + at_offset - 5),
        "fetched_at": _iso(T0 + at_offset),
        "trips": trips,
        "alerts": [],
        "vehicles": list(vehicles),
    }


def obs_gps(event_id, off, stop_code, static_data, *, acc=20.0, rec_off=None,
            reduced=False, lat=None, lon=None, route_version=1):
    if lat is None or lon is None:
        st = static_data["stops"][stop_code]
        lat, lon = st["latitude"], st["longitude"]
    return {
        "event_id": event_id,
        "route_version": route_version,
        "observed_at": T0 + off,
        "received_at": T0 + (off if rec_off is None else rec_off),
        "source": "IOS_BACKGROUND_LOCATION",
        "latitude": lat,
        "longitude": lon,
        "horizontal_accuracy_meters": acc,
        "reduced_accuracy": reduced,
    }


class RiderTrackerTests(unittest.TestCase):
    def setUp(self):
        self.static = synthetic_corridor()
        self.segments = [{"feed_id": "nqrw", "line": "N", "from_stop_id": "S0N", "to_stop_id": "S4N"}]
        self.ctx = {
            "trip_id": "trip-1",
            "destination_id": "dest-1",
            "intended_route_id": "route-n",
            "route_version": 1,
            "observation_revision": 1,
            "origin_observed_at": T0,
            "watch_lines": ["N", "W"],
        }

    def test_underground_gap_and_delayed_forecasts_preserve_ambiguity(self):
        t_n1 = make_trip("048000_N..N", "N", 120,
                         [("S0N", 120), ("S1N", 180), ("S2N", 240), ("S3N", 360), ("S4N", 480)])
        t_w1 = make_trip("048600_W..N", "W", 370,
                         [("S0N", 370), ("S1N", 500), ("S2N", 650), ("S3N", 800), ("S4N", 950)])
        t_n2 = make_trip("048700_N..N", "N", 380,
                         [("S0N", 380), ("S1N", 520), ("S2N", 680), ("S3N", 840), ("S4N", 1000)])
        snaps = [
            train_snapshot([t_n1, t_w1, t_n2], 60),
            # Backend continues polling MTA at t=240 while rider's phone has lost signal underground.
            train_snapshot([t_w1, t_n2], 240),
            # N1 disappears from feed at t=390 while underground gap is active; W1 & N2 depart around t=385..395.
            train_snapshot([t_w1, t_n2], 390),
            train_snapshot([t_n2], 540),
        ]

        # 1. Station proximity without platform check-in -> NEAR_STATION, NOT WAITING.
        obs_station = [obs_gps("e1", 50, "S0", self.static, acc=15.0)]
        st1, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                 intended_segments=self.segments, observations=obs_station,
                                 cutoff=T0 + 60, route_context=self.ctx)
        self.assertEqual("NEAR_STATION", st1["rider_phase"])
        self.assertEqual("POSSIBLY_INSIDE_STATION", st1["physical_state"])
        self.assertEqual("STATION_PROXIMITY_ONLY", st1["boarding_evidence"])

        # 2. Underground GPS/network gap across departures (t=120..400): retain N1 even after feed disappearance.
        st_gap, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                    intended_segments=self.segments, observations=obs_station,
                                    cutoff=T0 + 400, route_context=self.ctx)
        self.assertEqual("BOARDING_UNCERTAIN", st_gap["rider_phase"])
        self.assertEqual(3, len(st_gap["plausible_trains"]))
        self.assertTrue(any(t["feed_disappeared"] for t in st_gap["plausible_trains"]))
        self.assertTrue(st_gap["still_waiting_plausible"])
        self.assertTrue(st_gap["off_plan_plausible"])
        self.assertIsNone(st_gap["confirmed_train_id"])

        # 3. Live cutoff at t=400 had NO buffered observation received yet; later delayed arrival must not alter t=400.
        obs_buffered = obs_station + [
            # Buffered while underground at t=240 (near S2), uploaded only when surfacing at t=540.
            obs_gps("e2", 240, "S2", self.static, acc=25.0, rec_off=540),
        ]
        st_live_400, ck_400 = advance_tracker(static_data=self.static, snapshots=snaps,
                                              intended_segments=self.segments, observations=obs_buffered,
                                              cutoff=T0 + 400, route_context=self.ctx)
        self.assertEqual(3, len(st_live_400["plausible_trains"]))
        self.assertFalse(st_live_400["retroactive_advice_blocked"])

        # Delayed fixes cannot replay through a later checkpoint. Predicted
        # departures cannot disprove either W1 or N2 in reconstruction.
        obs_case_a = obs_buffered + [obs_gps("e3", 360, "S3", self.static, acc=20.0, rec_off=540)]
        st_a, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                  intended_segments=self.segments, observations=obs_case_a,
                                  cutoff=T0 + 540, route_context=self.ctx, previous_checkpoint=ck_400)
        self.assertEqual(3, len(st_a["plausible_trains"]))
        self.assertIsNone(st_a["singleton_compatible_train_id"])
        self.assertIsNone(st_a["confirmed_train_id"])
        self.assertFalse(st_a["physical_occupancy_established"])
        self.assertTrue(st_a["off_plan_plausible"])
        self.assertTrue(st_a["retroactive_advice_blocked"])
        self.assertFalse(st_a["is_reconstruction"])
        self.assertEqual(_iso(T0 + 50), st_a["rider_observed_at"])
        replay, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                    intended_segments=self.segments, observations=obs_case_a,
                                    cutoff=T0 + 540, route_context=self.ctx, reconstruction=True)
        self.assertEqual(3, len(replay["plausible_trains"]))
        self.assertTrue(replay["is_reconstruction"])
        self.assertIsNone(replay["confirmed_train_id"])

    def test_rider_confirmation_establishes_line_level_boarding_only(self):
        t_n1 = make_trip("048000_N..N", "N", 120,
                         [("S0N", 120), ("S1N", 240), ("S2N", 360), ("S3N", 480), ("S4N", 600)])
        t_n2 = make_trip("048600_N..N", "N", 900,
                         [("S0N", 900), ("S1N", 1020), ("S2N", 1140), ("S3N", 1260), ("S4N", 1380)])
        snaps = [train_snapshot([t_n1, t_n2], 60), train_snapshot([t_n2], 540)]
        obs = [
            obs_gps("e1", 50, "S0", self.static, acc=15.0),
            {"event_id": "conf-1", "route_version": 1, "observed_at": T0 + 535, "received_at": T0 + 540,
             "source": "RIDER_CONFIRMATION", "reported_line": "N", "reported_direction": "N"},
            obs_gps("e2", 360, "S2", self.static, acc=20.0, rec_off=540),
            obs_gps("e3", 480, "S3", self.static, acc=20.0, rec_off=540),
        ]
        st_b, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                  intended_segments=self.segments, observations=obs,
                                  cutoff=T0 + 540, route_context=self.ctx)
        self.assertEqual("RIDING", st_b["rider_phase"])
        self.assertEqual("RIDING_CONFIRMED", st_b["physical_state"])
        self.assertTrue(st_b["physical_occupancy_established"])
        self.assertIsNotNone(st_b["singleton_compatible_train_id"])
        self.assertIsNone(st_b["confirmed_train_id"])
        self.assertEqual("RIDER_REPORTED", st_b["occupancy_confidence"])
        self.assertFalse(st_b["stations_reachable_by_all"])
        self.assertTrue(st_b["retroactive_advice_blocked"])

    def test_parallel_road_travel_retains_off_plan_and_abstains(self):
        t_n1 = make_trip("048000_N..N", "N", 120,
                         [("S0N", 120), ("S1N", 240), ("S2N", 360), ("S3N", 480), ("S4N", 600)])
        snaps = [train_snapshot([t_n1], 60)]
        obs = [
            obs_gps("e1", 240, "S1", self.static, acc=25.0),
            obs_gps("e2", 360, "S2", self.static, acc=25.0),
        ]
        st, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                intended_segments=self.segments, observations=obs,
                                cutoff=T0 + 380, route_context=self.ctx)
        self.assertTrue(st["off_plan_plausible"])
        self.assertFalse(st["physical_occupancy_established"])
        self.assertIsNone(st["confirmed_train_id"])
        self.assertEqual("POSSIBLY_RIDING", st["rider_phase"])

    def test_express_bypass_with_weak_gps_near_skipped_local_station(self):
        t_nx = make_trip("048000_NX..N", "NX", 120,
                         [("S0N", 120), ("S2N", 300), ("S4N", 480)])
        snaps = [train_snapshot([t_nx], 60)]
        obs = [obs_gps("e1", 210, "S1", self.static, acc=80.0)]
        st, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                intended_segments=[{"feed_id": "nqrw", "line": "NX", "from_stop_id": "S0N", "to_stop_id": "S4N"}],
                                observations=obs, cutoff=T0 + 240, route_context=self.ctx)
        self.assertEqual(1, len(st["plausible_trains"]))
        self.assertIsNone(st["confirmed_train_id"])

    def test_forecast_error_ahead_of_schedule_does_not_falsely_eliminate(self):
        # Train predicted at S2 at t+500 actually passed S2 at t+220 (280s earlier than forecast, after boarding at t+120).
        t_n1 = make_trip("048000_N..N", "N", 120,
                         [("S0N", 120), ("S1N", 320), ("S2N", 500), ("S3N", 700), ("S4N", 900)])
        snaps = [train_snapshot([t_n1], 60)]
        obs = [obs_gps("e1", 220, "S2", self.static, acc=20.0)]
        st, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                intended_segments=self.segments, observations=obs,
                                cutoff=T0 + 250, route_context=self.ctx)
        self.assertEqual(1, len(st["plausible_trains"]))

    def test_missing_feed_and_stale_feed_and_missed_departure(self):
        # Incomplete feed -> unobserved_train_plausible stays True.
        snaps_missing = [train_snapshot([], 60, status="MISSING")]
        st_m, _ = advance_tracker(static_data=self.static, snapshots=snaps_missing,
                                  intended_segments=self.segments,
                                  observations=[obs_gps("e1", 50, "S0", self.static)],
                                  cutoff=T0 + 60, route_context=self.ctx)
        self.assertTrue(st_m["unobserved_train_plausible"])
        self.assertIn("MISSING_TRAIN_FEED", st_m["abstention_reasons"])

        # Stale feed (>180s) -> STALE_TRAIN_FEED.
        snaps_stale = [train_snapshot([], -300, status="AVAILABLE")]
        st_s, _ = advance_tracker(static_data=self.static, snapshots=snaps_stale,
                                  intended_segments=self.segments,
                                  observations=[obs_gps("e1", 50, "S0", self.static)],
                                  cutoff=T0 + 60, route_context=self.ctx)
        self.assertIn("STALE_TRAIN_FEED", st_s["abstention_reasons"])

        # Missed departure: train positively observed at S2 while rider still at S0.
        t_n1 = make_trip("048000_N..N", "N", 120,
                         [("S0N", 120), ("S1N", 240), ("S2N", 360), ("S4N", 600)])
        t_n2 = make_trip("048600_N..N", "N", 500,
                         [("S0N", 500), ("S1N", 620), ("S2N", 740), ("S4N", 980)])
        snaps_miss = [
            train_snapshot([t_n1], 60),
            train_snapshot([t_n1, t_n2], 490, vehicles=[
                {"trip_identity": t_n1["id"], "trip_id": t_n1["trip_id"], "stop_id": "S2N", "timestamp": T0 + 360}
            ]),
        ]
        st_miss, _ = advance_tracker(static_data=self.static, snapshots=snaps_miss,
                                     intended_segments=self.segments,
                                     observations=[obs_gps("e1", 495, "S0", self.static, acc=15.0)],
                                     cutoff=T0 + 500, route_context=self.ctx)
        self.assertTrue(st_miss["missed_departure_plausible"])
        self.assertEqual([t_n2["trip_id"]], [t["trip_id"].split(":")[4] for t in st_miss["plausible_trains"]])

    def test_wrong_direction_divergence_and_skipped_alighting(self):
        t_n1 = make_trip("048000_N..N", "N", 120,
                         [("S0N", 120), ("S1N", 240), ("S2N", 360), ("S3N", 480), ("S4N", 600)],
                         skipped=("S4N",))
        snaps = [train_snapshot([t_n1], 60)]
        # Skipped alighting flagged on hypothesis.
        st_skip, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                     intended_segments=self.segments,
                                     observations=[obs_gps("e1", 240, "S1", self.static)],
                                     cutoff=T0 + 260, route_context=self.ctx)
        self.assertTrue(st_skip["plausible_trains"][0]["alighting_skipped"])

        # Wrong direction: progresses S2 then reverses back to S0 (>500m reversal).
        st_rev, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                    intended_segments=self.segments,
                                    observations=[obs_gps("e1", 240, "S2", self.static),
                                                  obs_gps("e2", 360, "S0", self.static)],
                                    cutoff=T0 + 370, route_context=self.ctx)
        self.assertEqual("DIVERGED", st_rev["rider_phase"])
        self.assertIn("WRONG_DIRECTION", st_rev["abstention_reasons"])

        # Off-corridor divergence.
        st_off, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                    intended_segments=self.segments,
                                    observations=[obs_gps("e1", 240, "OFF", self.static)],
                                    cutoff=T0 + 260, route_context=self.ctx)
        self.assertEqual("DIVERGED", st_off["rider_phase"])
        self.assertIn("ROUTE_DIVERGENCE", st_off["abstention_reasons"])

    def test_aliasing_rollover_broad_ambiguity_and_out_of_order_replay(self):
        # Distinct start_times on same prefix do NOT silently merge.
        t_a = make_trip("048000_N..N", "N", 120, [("S0N", 120), ("S4N", 600)], start_time="08:00:00")
        t_b = make_trip("048000_N..N", "N", 130, [("S0N", 130), ("S4N", 610)], start_time="08:00:30")
        snaps = [train_snapshot([t_a], 60), train_snapshot([t_b], 120)]
        st_alias, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                      intended_segments=self.segments,
                                      observations=[obs_gps("e1", 50, "S0", self.static)],
                                      cutoff=T0 + 130, route_context=self.ctx)
        self.assertEqual(2, len(st_alias["plausible_trains"]))
        self.assertIn("AMBIGUOUS_TRAIN_IDENTITY_CHANGE", st_alias["abstention_reasons"])

        # Service-date rollover (start_date yesterday, epoch after midnight).
        t_roll = make_trip("143500_N..N", "N", 60, [("S0N", 60), ("S4N", 500)],
                           start_date="20261117", start_time="23:55:00")
        st_roll, _ = advance_tracker(static_data=self.static, snapshots=[train_snapshot([t_roll], 50)],
                                     intended_segments=self.segments,
                                     observations=[obs_gps("e1", 40, "S0", self.static)],
                                     cutoff=T0 + 70, route_context=self.ctx)
        self.assertEqual(1, len(st_roll["plausible_trains"]))

        # Broad ambiguity (>6 trains) preserves full set without truncation.
        many = [make_trip(f"048{i}00_N..N", "N", 60 + i * 10, [("S0N", 60 + i * 10), ("S4N", 600 + i * 10)],
                          start_time=f"08:0{i}:00") for i in range(8)]
        st_many, _ = advance_tracker(static_data=self.static, snapshots=[train_snapshot(many, 50)],
                                     intended_segments=self.segments,
                                     observations=[obs_gps("e1", 50, "S0", self.static)],
                                     cutoff=T0 + 200, route_context=self.ctx)
        self.assertTrue(st_many["broad_ambiguity"])
        self.assertEqual(8, len(st_many["plausible_trains"]))
        self.assertIn("BROAD_AMBIGUITY_ABSTAIN", st_many["abstention_reasons"])

        # Out-of-order & duplicate delivery produces identical reconstructed state.
        ordered_obs = [obs_gps("a", 50, "S0", self.static), obs_gps("b", 360, "S2", self.static),
                       obs_gps("c", 480, "S3", self.static)]
        shuffled_obs = [ordered_obs[2], ordered_obs[0], ordered_obs[1], ordered_obs[0]]
        st_ord, _ = advance_tracker(static_data=self.static, snapshots=[train_snapshot(many[:2], 60)],
                                    intended_segments=self.segments, observations=ordered_obs,
                                    cutoff=T0 + 500, route_context=self.ctx, reconstruction=True)
        st_shuf, _ = advance_tracker(static_data=self.static, snapshots=[train_snapshot(many[:2], 60)],
                                     intended_segments=self.segments, observations=shuffled_obs,
                                     cutoff=T0 + 500, route_context=self.ctx, reconstruction=True)
        self.assertEqual(st_ord["plausible_trains"], st_shuf["plausible_trains"])
        self.assertEqual(st_ord["rider_phase"], st_shuf["rider_phase"])

    def test_revocation_route_version_low_accuracy_restart_and_transfer(self):
        t_n1 = make_trip("048000_N..N", "N", 120,
                         [("S0N", 120), ("S1N", 240), ("S2N", 360), ("S3N", 480), ("S4N", 600)])
        snaps = [train_snapshot([t_n1], 60)]
        # Delayed observation after permission revocation cannot override revocation.
        obs_rev = [
            {"event_id": "rev", "route_version": 1, "observed_at": T0 + 200, "received_at": T0 + 200,
             "source": "PERMISSION_STATUS", "permission_revoked": True},
            obs_gps("late", 150, "S1", self.static, rec_off=250),
        ]
        st_rev, ck_rev = advance_tracker(static_data=self.static, snapshots=snaps,
                                         intended_segments=self.segments, observations=obs_rev,
                                         cutoff=T0 + 260, route_context=self.ctx)
        self.assertEqual("UNKNOWN", st_rev["rider_phase"])
        self.assertEqual("REVOKED", st_rev["evidence_quality"])

        # Route version mismatch ignored.
        st_ver, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                    intended_segments=self.segments,
                                    observations=[obs_gps("old", 50, "S2", self.static, route_version=1)],
                                    cutoff=T0 + 60, route_context=dict(self.ctx, route_version=2))
        self.assertIn("ROUTE_VERSION_MISMATCH_OBSERVATION_IGNORED", st_ver["abstention_reasons"])

        # Low accuracy / reduced accuracy abstains without pruning.
        st_acc, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                    intended_segments=self.segments,
                                    observations=[obs_gps("approx", 200, "OFF", self.static, acc=1200.0, reduced=True)],
                                    cutoff=T0 + 210, route_context=self.ctx)
        self.assertIn("LOW_ACCURACY_ABSTAIN", st_acc["abstention_reasons"])
        self.assertEqual(1, len(st_acc["plausible_trains"]))

        # Restart with missing historical snapshots retains checkpoint and flags unavailability.
        _, ck = advance_tracker(static_data=self.static, snapshots=snaps,
                                intended_segments=self.segments,
                                observations=[obs_gps("e1", 50, "S0", self.static)],
                                cutoff=T0 + 130, route_context=self.ctx)
        st_restart, _ = advance_tracker(static_data=self.static, snapshots=[],
                                        intended_segments=self.segments, observations=[],
                                        cutoff=T0 + 160, route_context=self.ctx, previous_checkpoint=ck)
        self.assertIn("HISTORICAL_SNAPSHOTS_UNAVAILABLE", st_restart["abstention_reasons"])
        self.assertEqual(1, len(st_restart["plausible_trains"]))

        # Multi-leg approaching transfer & transferring states.
        two_legs = [
            {"feed_id": "nqrw", "line": "N", "from_stop_id": "S0N", "to_stop_id": "S4N"},
            {"feed_id": "numbered", "line": "7", "from_stop_id": "S4N", "to_stop_id": "S5N"},
        ]
        st_xfer, _ = advance_tracker(static_data=self.static, snapshots=snaps,
                                     intended_segments=two_legs,
                                     observations=[obs_gps("e1", 240, "S2", self.static),
                                                   obs_gps("e2", 590, "S4", self.static, acc=20.0)],
                                     cutoff=T0 + 600, route_context=self.ctx)
        self.assertEqual("POSSIBLY_RIDING", st_xfer["rider_phase"])
        self.assertFalse(st_xfer["physical_occupancy_established"])
        self.assertFalse(st_xfer["stations_reachable_by_all"])

    def test_future_receipt_and_checkpoint_do_not_leak_across_cutoffs(self):
        event = obs_gps("future", 60, "S2", self.static, rec_off=81)
        future_feed = train_snapshot([make_trip("048000_N..N", "N", 65,
                                               [("S0N", 65), ("S4N", 500)])], 81)
        state, _ = advance_tracker(static_data=self.static, snapshots=[future_feed],
                                   intended_segments=self.segments, observations=[event],
                                   cutoff=T0 + 80, route_context=self.ctx)
        self.assertIsNone(state["rider_observed_at"])
        self.assertEqual([], state["plausible_trains"])
        _, ck = advance_tracker(static_data=self.static, snapshots=[future_feed],
                                intended_segments=self.segments, observations=[event],
                                cutoff=T0 + 85, route_context=self.ctx)
        replayed, _ = advance_tracker(static_data=self.static, snapshots=[future_feed],
                                      intended_segments=self.segments, observations=[event],
                                      cutoff=T0 + 80, route_context=self.ctx, previous_checkpoint=ck)
        self.assertEqual(state, replayed)

    def test_platform_checkin_and_road_progress_do_not_confirm_boarding(self):
        train = make_trip("048000_N..N", "N", 120, [("S0N", 120), ("S4N", 600)], skipped=("S4N",))
        wrong_platform = {"event_id": "checkin", "observed_at": T0 + 100, "source": "LEGACY_CHECKIN",
                          "state": "WAITING", "platform_stop_id": "S0S"}
        points = [obs_gps("road-a", 180, "S1", self.static), obs_gps("road-b", 210, "S2", self.static)]
        state, _ = advance_tracker(static_data=self.static, snapshots=[train_snapshot([train], 110)],
                                   intended_segments=self.segments, observations=[wrong_platform, *points],
                                   cutoff=T0 + 220, route_context=self.ctx)
        self.assertNotEqual("PLATFORM_REPORTED", state["boarding_evidence"])
        self.assertFalse(state["physical_occupancy_established"])
        self.assertNotIn("S4N", [stop["stop_id"] for stop in state["stations_reachable_by_some"]])
        self.assertFalse(state["stations_reachable_by_all"])
        right_platform = dict(wrong_platform, platform_stop_id="S0N")
        after_platform, _ = advance_tracker(static_data=self.static, snapshots=[train_snapshot([train], 110)],
                                           intended_segments=self.segments, observations=[right_platform, *points],
                                           cutoff=T0 + 220, route_context=self.ctx)
        self.assertEqual("PLATFORM_REPORTED", after_platform["boarding_evidence"])
        self.assertFalse(after_platform["physical_occupancy_established"])
