"""Pure on-train timing and hypothetical policy. Times are UTC epoch seconds."""
from dataclasses import dataclass
import math

BOARDING_MARGIN = 120
PREPARATION = 30
DELIVERY = 30
COOLDOWN = 600


@dataclass(frozen=True)
class Call:
    expected: float
    earliest: float | None
    latest: float | None
    provenance: str


@dataclass(frozen=True)
class Walk:
    expected: float
    upper: float | None
    provenance: str
    transfer_minimum: float = 0


@dataclass(frozen=True)
class Path:
    id: str
    exit_stop: str
    destination: str
    egress: Walk | None
    board_stop: str | None = None
    final_stop: str | None = None
    line: str | None = None
    direction: str | None = None
    transfer: Walk | None = None
    excluded: str | None = None


@dataclass(frozen=True)
class Hypothesis:
    id: str
    calls: dict[str, Call]
    ahead: set[str]
    reasons: tuple[str, ...] = ()
    unsupported_exits: dict[str, str] | None = None
    position: tuple[int, int] | None = None


@dataclass(frozen=True)
class Connection:
    id: str
    board_stop: str
    final_stop: str
    line: str
    direction: str
    departure: Call
    arrival: Call
    adjusted_departure: float
    adjusted_arrival: float
    support: int
    correction_evidence: tuple[dict, ...] = ()
    service_verified: bool = True
    incident: bool = False


@dataclass(frozen=True)
class Evidence:
    cutoff: float
    destination: str
    stay: Path
    alternatives: tuple[Path, ...]
    hypotheses: tuple[Hypothesis, ...]
    connections: tuple[Connection, ...]
    rider_expiry: float | None
    evidence_expiry: float | None
    occupancy: bool
    incident: bool
    evidence_class: str
    unresolved: tuple[str, ...] = ()
    profile_seal: str | None = None


def _duration(value):
    return math.isfinite(value) and value >= 0


def _invalid_call(call):
    return (not math.isfinite(call.expected)
            or call.earliest is not None and not (math.isfinite(call.earliest) and call.earliest <= call.expected)
            or call.latest is not None and not (math.isfinite(call.latest) and call.latest >= call.expected))


def _walk_invalid(walk):
    return (not _duration(walk.expected) or not _duration(walk.transfer_minimum)
            or walk.upper is not None and (not _duration(walk.upper) or walk.upper < walk.expected))


def _connection_options(evidence, path, inbound, adjusted):
    ready = inbound.expected + path.transfer.expected
    choices = []
    for train in evidence.connections:
        if (train.board_stop, train.final_stop, train.line, train.direction) != (
                path.board_stop, path.final_stop, path.line, path.direction):
            continue
        if _invalid_call(train.departure) or _invalid_call(train.arrival):
            continue
        departure = train.adjusted_departure if adjusted else train.departure.expected
        arrival = train.adjusted_arrival if adjusted else train.arrival.expected
        if (not all(map(_duration, (departure - ready, arrival - departure,
                                    train.departure.expected - evidence.cutoff,
                                    train.arrival.expected - train.departure.expected)))):
            continue
        slack = None
        if inbound.latest is not None and path.transfer.upper is not None and train.departure.earliest is not None:
            slack = (min(train.departure.earliest, train.adjusted_departure) - inbound.latest
                     - max(path.transfer.upper, path.transfer.transfer_minimum) - BOARDING_MARGIN)
        components = {"occupied_ride": inbound.expected - evidence.cutoff,
                      "alight_and_transfer": path.transfer.expected, "wait": departure - ready,
                      "connecting_ride": arrival - departure, "egress": path.egress.expected}
        choices.append(dict(seconds=sum(components.values()), components=components, connection=train.id,
                            boarding_slack=slack, catchable=slack is not None and slack >= 0,
                            historical_support=train.support if adjusted else 0,
                            correction_evidence=list(train.correction_evidence) if adjusted else [],
                            service_verified=train.service_verified, incident=train.incident,
                            timing_provenance=[inbound.provenance, train.departure.provenance,
                                               train.arrival.provenance, path.transfer.provenance,
                                               path.egress.provenance]))
    return choices


def _branch(evidence, hypothesis, path, adjusted):
    if path.destination != evidence.destination:
        return None, "DESTINATION_MISMATCH"
    if path.excluded:
        return None, path.excluded
    inbound = hypothesis.calls.get(path.exit_stop)
    if inbound is None:
        reason = (hypothesis.unsupported_exits or {}).get(path.exit_stop)
        return None, reason or "OCCUPIED_STOP_UNSUPPORTED"
    if _invalid_call(inbound) or not _duration(inbound.expected - evidence.cutoff):
        return None, "INVALID_OR_PAST_OCCUPIED_ARRIVAL"
    if path.egress is None or _walk_invalid(path.egress):
        return None, "EGRESS_UNVERIFIED"
    if path.board_stop is None:
        components = {"occupied_ride": inbound.expected - evidence.cutoff, "alight_and_transfer": 0,
                      "wait": 0, "connecting_ride": 0, "egress": path.egress.expected}
        return dict(seconds=sum(components.values()), components=components, connection=None, boarding_slack=None,
                    catchable=True, historical_support=0, correction_evidence=[],
                    service_verified=True, incident=False,
                    timing_provenance=[inbound.provenance, path.egress.provenance]), None
    if path.transfer is None or _walk_invalid(path.transfer):
        return None, "DIRECTIONAL_TRANSFER_WALK_UNVERIFIED"
    choices = _connection_options(evidence, path, inbound, adjusted)
    if not choices:
        return None, "NO_TIMED_DIRECTIONAL_CONNECTION"
    best = min(choices, key=lambda choice: (not choice["catchable"], choice["seconds"], choice["connection"]))
    return best, None


def _pair(evidence, hypothesis, path, adjusted):
    stay, stay_reason = _branch(evidence, hypothesis, evidence.stay, adjusted)
    switch, switch_reason = _branch(evidence, hypothesis, path, adjusted)
    return dict(stay=stay, switch=switch, stay_reason=stay_reason, switch_reason=switch_reason,
                saving=stay["seconds"] - switch["seconds"] if stay and switch else None,
                catchable=bool(stay and switch and stay["catchable"] and switch["catchable"]),
                service_verified=bool(stay and switch and stay["service_verified"] and switch["service_verified"]),
                incident=bool(stay and switch and (stay["incident"] or switch["incident"])))


def _comparison(evidence, hypothesis, path):
    raw = _pair(evidence, hypothesis, path, False)
    adjusted = _pair(evidence, hypothesis, path, True)
    exit_call = hypothesis.calls.get(path.exit_stop)
    stay_call = hypothesis.calls.get(evidence.stay.exit_stop)
    deadline = None
    if (path.exit_stop in hypothesis.ahead and evidence.stay.exit_stop in hypothesis.ahead
            and exit_call and stay_call and raw["catchable"] and adjusted["catchable"]
            and None not in (exit_call.earliest, evidence.rider_expiry, evidence.evidence_expiry)):
        deadline = min(exit_call.earliest - PREPARATION, evidence.rider_expiry, evidence.evidence_expiry) - DELIVERY
    switch_support = (adjusted["switch"] or {}).get("historical_support", 0)
    stay_support = (adjusted["stay"] or {}).get("historical_support", 0)
    return dict(hypothesis=hypothesis.id, raw=raw, adjusted=adjusted, dispatch_deadline=deadline,
                assumed_aboard=True, exit_ahead=path.exit_stop in hypothesis.ahead,
                stay_exit_ahead=evidence.stay.exit_stop in hypothesis.ahead,
                predicted_faster=raw["saving"] is not None and raw["saving"] > 0,
                currently_actionable=deadline is not None and evidence.cutoff < deadline,
                historical_status="PARTIALLY_ADJUSTED" if switch_support or stay_support else "UNSUPPORTED_RAW_FALLBACK",
                alternative_historical_support=switch_support,
                raw_adjusted_disagreement=raw["saving"] is not None and adjusted["saving"] is not None
                and ((raw["saving"] > 0) != (adjusted["saving"] > 0)
                     or _passes(raw, 0) != _passes(adjusted, 0)),
                reasons=list(hypothesis.reasons))


def _passes(pair, absolute):
    return (pair["saving"] is not None and pair["saving"] > 0
            and pair["saving"] >= max(0.1 * pair["stay"]["seconds"], absolute))


def _policy(evidence, conditional, blockers, absolute, require_incident):
    candidates = []
    failures = set()
    raw_threshold_paths = []
    for path, pairs in conditional.items():
        if pairs and all(_passes(pair["raw"], absolute) for pair in pairs):
            raw_threshold_paths.append(path)
        if not pairs or any(p["raw"]["saving"] is None or p["adjusted"]["saving"] is None for p in pairs):
            failures.add("INCOMPLETE_COMPARISON")
        elif any(not p["raw"]["catchable"] or not p["adjusted"]["catchable"] for p in pairs):
            failures.add("CATCHABILITY_UNSUPPORTED")
        elif any(not p["raw"]["service_verified"] or not p["adjusted"]["service_verified"] for p in pairs):
            failures.add("SERVICE_SCOPE_UNVERIFIED")
        elif require_incident and not all(evidence.incident or p["raw"]["incident"] and p["adjusted"]["incident"]
                                          for p in pairs):
            failures.add("NO_RELEVANT_INCIDENT")
        elif any(not p["currently_actionable"] for p in pairs):
            failures.add("EXIT_OR_DEADLINE_UNSUPPORTED")
        elif len({pair[mode]["switch"]["connection"] for pair in pairs for mode in ("raw", "adjusted")}) != 1:
            failures.add("CONNECTING_DEPARTURE_INSTRUCTION_AMBIGUOUS")
        elif any(not _passes(p["raw"], absolute) or not _passes(p["adjusted"], absolute) for p in pairs):
            failures.add("PAIRED_THRESHOLD_OR_CORROBORATION_FAILED")
        else:
            candidates.append((min(min(p["raw"]["saving"], p["adjusted"]["saving"]) for p in pairs),
                               path, min(p["dispatch_deadline"] for p in pairs),
                               all(p["alternative_historical_support"] > 0 for p in pairs)))
    raw_only = sorted(path for _, path, _, supported in candidates if not supported)
    model = [candidate for candidate in candidates if candidate[-1]]
    reason = (blockers[0] if blockers else "HISTORICAL_CORROBORATION_UNSUPPORTED" if raw_only and not model
              else sorted(failures)[0] if failures and not model else "NO_ALTERNATIVE" if not model else None)
    result = dict(eligible=False, reason=reason, path=None, deadline=None, least_paired_saving=None,
                  raw_only_paths=raw_only, raw_threshold_paths=sorted(raw_threshold_paths),
                  model_supported_paths=sorted(p[1] for p in model),
                  comparison_failures=sorted(failures), forecast_basis="MODEL_AND_RAW" if model else "RAW_ONLY")
    if reason is None:
        gain, path, deadline, _ = sorted(model, key=lambda item: (-item[0], item[1]))[0]
        result.update(path=path, deadline=deadline, least_paired_saving=gain, reason="AWAITING_DISTINCT_SOURCE")
    return result


def evaluate_remaining(evidence):
    """Compare each instruction and Stay within each fixed occupied-run assumption."""
    conditional = {path.id: [_comparison(evidence, hypothesis, path) for hypothesis in evidence.hypotheses]
                   for path in evidence.alternatives}
    blockers = list(evidence.unresolved)
    if not evidence.occupancy:
        blockers.append("PHYSICAL_OCCUPANCY_UNESTABLISHED")
    if not evidence.hypotheses:
        blockers.append("NO_OCCUPIED_HYPOTHESES")
    if evidence.rider_expiry is None or evidence.cutoff >= evidence.rider_expiry:
        blockers.append("RIDER_OR_BOARDING_EVIDENCE_EXPIRED")
    if evidence.evidence_expiry is None or evidence.cutoff >= evidence.evidence_expiry:
        blockers.append("TRANSIT_OR_CONTEXT_EXPIRED")
    if evidence.evidence_class in {"reconstruction", "preview"}:
        blockers.append("RESEARCH_ONLY_EVIDENCE_CLASS")
    policies = {
        f"{name}_{'incident' if incident else 'timing'}": _policy(evidence, conditional, blockers, absolute, incident)
        for name, absolute in (("relative", 0), ("combined", 180)) for incident in (True, False)
    }
    all_pairs = [pair for pairs in conditional.values() for pair in pairs]
    action = "UNDETERMINED"
    if all_pairs:
        action = "MONITOR"
        if policies["relative_timing"]["path"]:
            action = "SWITCH"
        elif not blockers and all(p["currently_actionable"] and p["raw"]["catchable"]
                                  and p["adjusted"]["catchable"]
                                  and p["raw"]["saving"] <= 0 and p["adjusted"]["saving"] <= 0 for p in all_pairs):
            action = "STAY"
    return dict(schema_version="remaining-journey-v1", cutoff=evidence.cutoff,
                evidence_class=evidence.evidence_class, profile_seal=evidence.profile_seal,
                instruction_paths=[path.id for path in evidence.alternatives], conditional=conditional,
                assessment={"action": action, "reasons": list(dict.fromkeys(blockers))},
                policies=policies)


def finalize_shadow(result, commit, source, previous):
    """Advance hypothetical policy state after the caller checks trip revisions."""
    policies, tracking = {}, {}
    dispatched_paths = {name: list(paths) for name, paths in previous.get("dispatched_paths", {}).items()}
    cutoff = result["cutoff"]
    for name, old in result["policies"].items():
        policy = dict(old)
        path = policy["path"]
        prior = previous.get(name) or previous.get(path) or {}
        if path and prior.get("path", path) != path:
            prior = {}
        count = prior.get("count", 0)
        deadline = policy["deadline"]
        if path and deadline is not None:
            seen = list(prior.get("sources") or ([prior["source"]] if prior.get("source") else []))
            if commit < deadline and source and source not in seen and count < 2:
                seen.append(source)
                count += 1
            policy.update(stability=count, useful_notice_seconds=max(0, deadline - commit),
                          first_seen=prior.get("first_seen", cutoff))
            if commit >= deadline:
                policy["reason"] = "DEADLINE_EXPIRED_DURING_STABILITY" if count < 2 else "DEADLINE_EXPIRED_AT_COMMIT"
            elif count < 2:
                policy["reason"] = "AWAITING_DISTINCT_SOURCE"
            elif prior.get("dispatched") is not None or path in dispatched_paths.get(name, []):
                policy["reason"] = "DUPLICATE_OPPORTUNITY"
            elif commit - previous.get("last_dispatch", {}).get(name, -math.inf) < COOLDOWN:
                policy["reason"] = "COOLDOWN"
            else:
                policy.update(reason="ELIGIBLE", eligible=True)
                dispatched_paths.setdefault(name, []).append(path)
            tracking[name] = dict(path=path, sources=seen, count=count, first_seen=policy["first_seen"],
                                  dispatched=commit if policy["eligible"] else prior.get("dispatched"))
        elif previous.get(name, {}).get("count") == 1 and previous[name].get("dispatched") is None:
            policy["lost_while_awaiting_stability"] = True
        policies[name] = policy
    last_dispatch = dict(previous.get("last_dispatch", {}))
    last_dispatch.update({name: commit for name, policy in policies.items() if policy["eligible"]})
    tracking["last_dispatch"] = last_dispatch
    tracking["dispatched_paths"] = dispatched_paths
    return dict(result, policies=policies, commit_cutoff=commit), tracking
