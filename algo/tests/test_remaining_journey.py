"""Independent remaining-time oracles. Positive occupancy and bounds are synthetic."""
from dataclasses import replace

import unittest

from stayorswitch.remaining_journey import (
    Call, Connection, Evidence, Hypothesis, Path, Walk, evaluate_remaining,
    finalize_shadow,
)

CUTOFF = 2_000_000_000
DESTINATION = "fixture-destination"


def call(expected, earliest, latest):
    return Call(CUTOFF + expected, CUTOFF + earliest, CUTOFF + latest, "synthetic")


def fixture():
    stay = Path("stay", "ZN", DESTINATION, Walk(120, 120, "synthetic"))
    switch = Path("switch", "XN", DESTINATION, Walk(120, 120, "synthetic"),
                  "YN", "CS", "C", "S", Walk(60, 90, "synthetic"))
    hypothesis = Hypothesis("H", {"XN": call(600, 570, 630), "ZN": call(1800, 1770, 1830)},
                            {"XN", "ZN"})
    connector = Connection("C1", "YN", "CS", "C", "S", call(900, 870, 930),
                           call(1380, 1350, 1410), 900 + CUTOFF, 1380 + CUTOFF, 2)
    return Evidence(CUTOFF, DESTINATION, stay, (switch,), (hypothesis,), (connector,),
                    rider_expiry=CUTOFF + 90, evidence_expiry=CUTOFF + 180,
                    occupancy=True, incident=True, evidence_class="synthetic")


class RemainingJourneyTests(unittest.TestCase):
    def test_independent_numeric_oracle(self):
        result = evaluate_remaining(fixture())
        pair = result["conditional"]["switch"][0]
        assert pair["raw"]["stay"]["seconds"] == 1920
        assert pair["raw"]["switch"]["components"] == {
            "occupied_ride": 600, "alight_and_transfer": 60, "wait": 240,
            "connecting_ride": 480, "egress": 120,
        }
        assert pair["raw"]["switch"]["seconds"] == 1500
        assert pair["raw"]["saving"] == 420
        assert pair["raw"]["switch"]["boarding_slack"] == 30
        assert pair["dispatch_deadline"] == CUTOFF + 60
        committed, _ = finalize_shadow(result, CUTOFF + 1, "source-2", {
            "switch": {"source": "source-1", "count": 1, "first_seen": CUTOFF - 30},
        })
        assert committed["policies"]["relative_incident"]["eligible"]

    def test_paired_ordering_and_different_egress(self):
        evidence = fixture()
        h = evidence.hypotheses[0]
        faster_stay = replace(h, calls={**h.calls, "ZN": call(1200, 1170, 1230)})
        result = evaluate_remaining(replace(evidence, hypotheses=(faster_stay,)))
        self.assertEqual(result["assessment"]["action"], "STAY")
        switch = replace(evidence.alternatives[0], egress=Walk(150, 150, "synthetic"))
        result = evaluate_remaining(replace(evidence, alternatives=(switch,)))
        self.assertEqual(result["conditional"]["switch"][0]["raw"]["saving"], 390)
        mismatch = replace(switch, destination="transfer-station")
        result = evaluate_remaining(replace(evidence, alternatives=(mismatch,)))
        self.assertEqual(result["conditional"]["switch"][0]["raw"]["switch_reason"], "DESTINATION_MISMATCH")

    def test_margin_boundary_and_later_train(self):
        evidence = fixture()
        train = evidence.connections[0]
        for departure, slack in ((839, -1), (840, 0)):
            with self.subTest(departure=departure):
                variant = replace(train, departure=call(900, departure, 930))
                pair = evaluate_remaining(replace(evidence, connections=(variant,)))["conditional"]["switch"][0]
                self.assertEqual(pair["raw"]["switch"]["boarding_slack"], slack)
                self.assertEqual(pair["raw"]["catchable"], slack >= 0)
        early = replace(train, id="early", departure=call(760, 730, 790),
                        adjusted_departure=CUTOFF + 760, arrival=call(1300, 1280, 1320),
                        adjusted_arrival=CUTOFF + 1300)
        result = evaluate_remaining(replace(evidence, connections=(early, train)))
        self.assertEqual(result["conditional"]["switch"][0]["raw"]["switch"]["connection"], "C1")

    def test_multiple_hypotheses_preserve_paired_savings_and_agree_on_exit(self):
        evidence = fixture()
        first = evidence.hypotheses[0]
        second = Hypothesis("H2", {"XN": call(620, 590, 650), "ZN": call(1860, 1830, 1890)}, first.ahead)
        result = evaluate_remaining(replace(evidence, hypotheses=(first, second)))
        self.assertEqual([p["raw"]["saving"] for p in result["conditional"]["switch"]], [420, 480])
        self.assertEqual(result["policies"]["relative_timing"]["least_paired_saving"], 420)
        uncertain = replace(second, ahead={"ZN"})
        result = evaluate_remaining(replace(evidence, hypotheses=(first, uncertain)))
        self.assertIsNone(result["policies"]["relative_timing"]["path"])
        self.assertFalse(result["conditional"]["switch"][1]["currently_actionable"])

    def test_conditional_only_and_stale_evidence(self):
        evidence = fixture()
        variants = (
            (replace(evidence, occupancy=False), "PHYSICAL_OCCUPANCY_UNESTABLISHED"),
            (replace(evidence, unresolved=("OFF_PLAN_PLAUSIBLE", "UNOBSERVED_TRAIN_PLAUSIBLE",
                                            "STILL_WAITING_PLAUSIBLE", "MISSED_DEPARTURE_PLAUSIBLE")),
             "OFF_PLAN_PLAUSIBLE"),
            (replace(evidence, rider_expiry=CUTOFF), "RIDER_OR_BOARDING_EVIDENCE_EXPIRED"),
            (replace(evidence, evidence_expiry=CUTOFF), "TRANSIT_OR_CONTEXT_EXPIRED"),
            (replace(evidence, evidence_class="reconstruction"), "RESEARCH_ONLY_EVIDENCE_CLASS"),
            (replace(evidence, unresolved=("HISTORICAL_SNAPSHOTS_UNAVAILABLE",)), "HISTORICAL_SNAPSHOTS_UNAVAILABLE"),
        )
        for variant, reason in variants:
            with self.subTest(reason=reason):
                result = evaluate_remaining(variant)
                self.assertEqual(result["conditional"]["switch"][0]["raw"]["saving"], 420)
                self.assertIn(reason, result["assessment"]["reasons"])
                self.assertTrue(all(p["path"] is None for p in result["policies"].values()))

    def test_missing_skipped_or_passed_calls_and_unverified_walk(self):
        evidence = fixture()
        h = evidence.hypotheses[0]
        for reason in ("OCCUPIED_STOP_SKIPPED_OR_NO_DATA", "OCCUPIED_RUN_CONTINUITY_UNAVAILABLE",
                       "OCCUPIED_EXIT_PASSED_OR_AT_CUTOFF", "OCCUPIED_SERVICE_PATTERN_UNVERIFIED"):
            variant = replace(h, calls={"ZN": h.calls["ZN"]}, unsupported_exits={"XN": reason})
            pair = evaluate_remaining(replace(evidence, hypotheses=(variant,)))["conditional"]["switch"][0]
            self.assertEqual(pair["raw"]["switch_reason"], reason)
        for alternative, expected in (
            (replace(evidence.alternatives[0], transfer=None), "DIRECTIONAL_TRANSFER_WALK_UNVERIFIED"),
            (replace(evidence.alternatives[0], direction="N"), "NO_TIMED_DIRECTIONAL_CONNECTION"),
            (replace(evidence.alternatives[0], final_stop="UNSERVED"), "NO_TIMED_DIRECTIONAL_CONNECTION"),
            (replace(evidence.alternatives[0], excluded="UNSUPPORTED_ADDITIONAL_TRANSFERS"), "UNSUPPORTED_ADDITIONAL_TRANSFERS"),
        ):
            pair = evaluate_remaining(replace(evidence, alternatives=(alternative,)))["conditional"]["switch"][0]
            self.assertEqual(pair["raw"]["switch_reason"], expected)

    def test_raw_fallback_and_disagreement(self):
        evidence = fixture()
        train = evidence.connections[0]
        result = evaluate_remaining(replace(evidence, connections=(replace(train, support=0),)))
        self.assertEqual(result["policies"]["relative_incident"]["raw_only_paths"], ["switch"])
        self.assertEqual(result["policies"]["relative_incident"]["reason"], "HISTORICAL_CORROBORATION_UNSUPPORTED")
        altered = replace(train, adjusted_arrival=CUTOFF + 1980)
        result = evaluate_remaining(replace(evidence, connections=(altered,)))
        pair = result["conditional"]["switch"][0]
        self.assertEqual(pair["adjusted"]["switch"]["seconds"], 2100)
        self.assertTrue(pair["raw_adjusted_disagreement"])
        self.assertIsNone(result["policies"]["relative_timing"]["path"])

    def test_both_branches_transfer_and_share_a_prefix(self):
        evidence = fixture()
        h = evidence.hypotheses[0]
        h = replace(h, calls={**h.calls, "ZN": call(700, 670, 730)})
        stay = replace(evidence.stay, board_stop="BN", final_stop="DS", line="D", direction="S",
                       transfer=Walk(90, 100, "synthetic"), egress=Walk(180, 180, "synthetic"))
        connector = Connection("stay-C", "BN", "DS", "D", "S", call(1100, 1000, 1130),
                               call(1740, 1710, 1770), CUTOFF + 1100, CUTOFF + 1740, 1)
        result = evaluate_remaining(replace(evidence, hypotheses=(h,), stay=stay,
                                            connections=(*evidence.connections, connector)))
        pair = result["conditional"]["switch"][0]
        self.assertEqual(pair["raw"]["stay"]["components"], {
            "occupied_ride": 700, "alight_and_transfer": 90, "wait": 310,
            "connecting_ride": 640, "egress": 180,
        })
        self.assertEqual(pair["raw"]["stay"]["seconds"], 1920)
        self.assertEqual(pair["raw"]["saving"], 420)

    def test_stability_deadline_and_duplicate(self):
        result = evaluate_remaining(fixture())
        one, state = finalize_shadow(result, CUTOFF, "source-1", {})
        repeated, state = finalize_shadow(result, CUTOFF + 1, "source-1", state)
        self.assertEqual(one["policies"]["relative_incident"]["stability"], 1)
        self.assertEqual(repeated["policies"]["relative_incident"]["stability"], 1)
        expired, _ = finalize_shadow(result, CUTOFF + 60, "source-2", state)
        self.assertEqual(expired["policies"]["relative_incident"]["reason"], "DEADLINE_EXPIRED_DURING_STABILITY")
        self.assertFalse(expired["policies"]["relative_incident"]["eligible"])
        sent, state = finalize_shadow(result, CUTOFF + 10, "source-2", state)
        self.assertTrue(sent["policies"]["relative_incident"]["eligible"])
        self.assertEqual(sent["policies"]["relative_incident"]["useful_notice_seconds"], 50)
        repeat, _ = finalize_shadow(result, CUTOFF + 11, "source-3", state)
        self.assertEqual(repeat["policies"]["relative_incident"]["reason"], "DUPLICATE_OPPORTUNITY")

    def test_thresholds_and_incident_gate(self):
        evidence = fixture()
        train = evidence.connections[0]
        h = evidence.hypotheses[0]
        h = replace(h, calls={"XN": call(250, 230, 270), "ZN": call(1080, 1050, 1110)})
        train = replace(train, departure=call(650, 620, 680), arrival=call(930, 900, 960),
                        adjusted_departure=CUTOFF + 650, adjusted_arrival=CUTOFF + 930)
        result = evaluate_remaining(replace(evidence, incident=False, hypotheses=(h,), connections=(train,)))
        self.assertEqual(result["conditional"]["switch"][0]["raw"]["saving"], 150)
        self.assertEqual(result["policies"]["relative_incident"]["reason"], "NO_RELEVANT_INCIDENT")
        self.assertIsNotNone(result["policies"]["relative_timing"]["path"])
        self.assertIsNone(result["policies"]["combined_timing"]["path"])


class RemainingEvidenceTests(unittest.TestCase):
    def test_tracker_shortened_update_keeps_identity_and_4b_abstains(self):
        from copy import deepcopy
        from test_rider_tracker import T0, make_trip, train_snapshot, synthetic_corridor, obs_gps
        from stayorswitch.remaining_evidence import project_remaining, replay_remaining
        from stayorswitch.rider_tracker import advance_tracker

        static = synthetic_corridor()
        segments = [
            {"feed_id": "nqrw", "line": "N", "from_stop_id": "S0N", "to_stop_id": "S4N"},
            {"feed_id": "nqrw", "line": "W", "from_stop_id": "S4N", "to_stop_id": "DN"},
        ]
        context = dict(destination_id="dest", intended_route_id="stay", route_version=1,
                       observation_revision=1, origin_observed_at=T0, watch_lines=["N"])
        run = make_trip("n1", "N", 30,
                        [("S0N", 30), ("S1N", 100), ("S2N", 300), ("S3N", 600), ("S4N", 800)])
        report = dict(event_id="rider", route_version=1, observed_at=T0 + 40, received_at=T0 + 40,
                      source="RIDER_CONFIRMATION", reported_line="N", reported_direction="N")
        first = train_snapshot([run], 60)
        state, checkpoint = advance_tracker(static_data=static, snapshots=[first], intended_segments=segments,
                                            observations=[report], cutoff=T0 + 60, route_context=context)
        self.assertTrue(state["physical_occupancy_established"])
        self.assertTrue(state["off_plan_plausible"])
        self.assertIsNone(state["confirmed_train_id"])
        shortened = dict(deepcopy(run), timestamp=T0 + 140, stop_updates=run["stop_updates"][1:])
        fresh = train_snapshot([shortened], 150)
        frames = [first, fresh]
        gps = obs_gps("gps", 149, "S1", static)
        state2, _ = advance_tracker(static_data=static, snapshots=frames, intended_segments=segments,
                                    observations=[report, gps], cutoff=T0 + 150, route_context=context,
                                    previous_checkpoint=checkpoint)
        self.assertEqual(state["singleton_compatible_train_id"], state2["singleton_compatible_train_id"])
        self.assertFalse(state2["plausible_trains"][0]["feed_disappeared"])
        self.assertFalse(state2["plausible_trains"][0]["upper_position_established"])
        self.assertFalse(state2["physical_occupancy_established"])
        self.assertGreater(state2["rider_evidence_expires_at"], state2["boarding_evidence_expires_at"])

        def row(name, role, exit_stop):
            return dict(id=name, role=role, exit_stop=exit_stop, board_stop="S4N", final_stop="DN",
                        line="W", direction="N", published_transfer={"min_transfer_time": "60"},
                        transfer_walk=dict(expected=40, upper=80, provenance="synthetic"),
                        egress=dict(expected=60, upper=90, provenance="synthetic"),
                        verified_at="fixture", accessibility="VERIFIED_FOR_RESEARCH_PROFILE", status="fixture")

        static.update(sha256="fixture", transfers=[{"min_transfer_time": "60"}])
        manifest = dict(version="synthetic", static={"sha256": "fixture"},
                        occupied=dict(line="N", direction="N", boarding_stop="S0N", feed_id="nqrw"),
                        destination={"verified_destination_ids": ["dest"]},
                        ordered_service_patterns={"N": static["route_patterns"]["N"], "W": [["S4N", "DN"]]},
                        paths=[row("stay", "stay", "S4N"), row("switch", "switch", "S2N")])
        trip_context = dict(reference_id="stay", destination_id="dest", directional_segments={"stay": segments},
                            expires=T0 + 600, evidence_expires=T0 + 500, request=True)
        result, source = project_remaining(trip_context, state2, frames, static, None, manifest=manifest)
        self.assertIn("OFF_PLAN_PLAUSIBLE", result["assessment"]["reasons"])
        self.assertIn("RIDER_OR_BOARDING_EVIDENCE_EXPIRED", result["assessment"]["reasons"])
        self.assertIn("UPPER_POSITION_UNBOUNDED", result["conditional"]["switch"][0]["reasons"])
        self.assertEqual(replay_remaining(result["replay_input"])["conditional"], result["conditional"])
        future = dict(fresh, fetched_at="2026-11-18T14:00:00Z")
        replay, same = project_remaining(trip_context, state2, [*frames, future], static, None, manifest=manifest)
        self.assertEqual(source, same)
        self.assertEqual(result["conditional"], replay["conditional"])
        missing_history, _ = project_remaining(dict(trip_context, request=None), state2, [], static, None,
                                                manifest=manifest)
        self.assertIn("ROUTE_CONTEXT_UNAVAILABLE", missing_history["assessment"]["reasons"])
