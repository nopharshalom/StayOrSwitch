"""Published v2 trip and evaluation response types."""
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Instruction(Wire):
    line: str
    station: str
    direction: str | None
    exit: str


class PlaceMatch(Wire):
    place_id: str
    name: str
    secondary: str


class PlacesMatches(Wire):
    suggestions: list[PlaceMatch]


class Attribution(Wire):
    name: str
    uri: str | None


class Place(Wire):
    place_id: str
    label: str
    latitude: float
    longitude: float
    attributions: list[Attribution]


class PlannedLeg(Wire):
    mode: Literal["WALK", "SUBWAY"]
    origin: str
    destination: str
    seconds: float | None
    departure_at: str | None
    arrival_at: str | None
    wait_before_seconds: float | None


class Candidate(Wire):
    id: str
    instructions: list[Instruction]
    planned_arrival_at: str | None = None
    planned_seconds: float | None = None
    first_departure_at: str | None = None
    supported: bool = True
    access_verified: bool = True
    pattern_id: str | None = None
    legs: list[PlannedLeg] | None = None


class Candidates(Wire):
    candidate_set_id: str | None
    routes: list[Candidate]
    expires_at: str | None = None
    reason: str | None = None


class Advice(Wire):
    action: Literal["STAY", "SWITCH", "MONITOR", "UNDETERMINED"]
    route_id: str | None
    basis: str
    estimated_savings_seconds: float | None
    reference: str | None = None
    stay_seconds: float | None = None
    alternative_id: str | None = None
    alternative_seconds: float | None = None
    timed_alternatives: int | None = None
    supplied_alternatives: int | None = None
    forecast_source: Literal["raw", "model"] | None = None
    strict_action: str | None = None


class Comparison(Wire):
    action: Literal["STAY", "SWITCH", "UNDETERMINED", "NOT_APPLICABLE"]
    recommended_itinerary_id: str | None
    estimated_savings_seconds: float | None
    best_alternative_savings_seconds: float | None
    comparison_complete: bool
    comparison_scope: Literal["SUPPLIED_ITINERARIES"]
    shared_incident_alternatives: list[str]
    reason_codes: list[str]


class Notification(Wire):
    eligible: bool
    reason: str


class Feed(Wire):
    feed_id: str
    status: Literal["FRESH", "MISSING", "STALE"]
    source_updated_at: str | None
    fetched_at: str | None
    reason_codes: list[str]


class Evaluation(Wire):
    data_mode: Literal["live"]
    trip_id: str
    route_version: int
    reference_id: str
    cutoff: str
    expires_at: str
    profile_seal: str
    estimates_seconds: dict[str, float | None]
    raw_estimates_seconds: dict[str, float | None] | None = None
    adjusted_estimates_seconds: dict[str, float | None] | None = None
    historical_endpoint_counts: dict[str, int] | None = None
    route_evidence: dict[str, list[str]]
    comparison: Comparison
    advice: Advice
    user_action: str | None
    notification: Notification
    instructions: list[Instruction] | None
    feed_status: list[Feed]
    event_family: str | None
    recommendation_id: str | None


class HypothesisReachableStation(Wire):
    stop_id: str
    station_family_id: str
    min_arrival_at: str | None = None
    max_arrival_at: str | None = None
    timing_known: bool = False
    reachable_from_all_positions: bool = False


class TrainHypothesisSummary(Wire):
    canonical_id: str
    trip_id: str | None = None
    feed_id: str
    line: str
    direction: Literal["N", "S"] | None = None
    on_intended_route: bool
    shared_track_alternative: bool
    boarding_stop_id: str
    feasible_stop_indices: tuple[int, int]
    ordered_stops: list[str]
    reachable_stations: list[HypothesisReachableStation]
    earliest_arrival_at: str | None = None
    latest_arrival_at: str | None = None
    source_updated_at: str | None = None
    acquired_at: str | None = None
    upper_position_established: bool = False
    vehicle_observed_at: str | None = None
    timing_bounded: bool = False
    feed_disappeared: bool = False
    alighting_skipped: bool = False


class StationReachabilitySummary(Wire):
    stop_id: str
    station_family_id: str
    min_arrival_at: str | None = None
    max_arrival_at: str | None = None
    timing_known: bool = False
    supporting_hypothesis_ids: list[str]


class InferredJourneyState(Wire):
    schema_version: str
    physical_state: Literal[
        "CONFIRMED_ORIGIN", "APPROACHING_STATION", "POSSIBLY_INSIDE_STATION",
        "WAITING_PLATFORM", "BOARDING_UNCERTAIN", "POSSIBLY_RIDING",
        "RIDING_CONFIRMED", "APPROACHING_TRANSFER", "TRANSFERRING",
        "UNKNOWN_OR_DIVERGED", "ENDED",
    ]
    rider_phase: str
    occupancy_confidence: Literal["NONE", "AMBIGUOUS", "CONFIRMED_TRAIN", "RIDER_REPORTED", "OFF_PLAN"]
    boarding_evidence: str
    physical_occupancy_established: bool
    singleton_compatible_train_id: str | None = None
    confirmed_train_id: str | None = None
    plausible_trains: list[TrainHypothesisSummary]
    still_waiting_plausible: bool
    missed_departure_plausible: bool
    off_plan_plausible: bool
    unobserved_train_plausible: bool
    unknown_plausible: bool
    direction: Literal["N", "S"] | None = None
    service_pattern_stops: list[str]
    stations_reachable_by_some: list[StationReachabilitySummary]
    stations_reachable_by_all: list[StationReachabilitySummary]
    rider_observed_at: str | None = None
    observation_received_at: str | None = None
    transit_source_at: str | None = None
    transit_fetched_at: str | None = None
    decision_cutoff: str
    reconstruction_cutoff: str | None = None
    is_reconstruction: bool = False
    delayed_observation_count: int = 0
    retroactive_advice_blocked: bool = False
    boarding_observed_at: str | None = None
    boarding_evidence_expires_at: str | None = None
    rider_evidence_expires_at: str | None = None
    transit_evidence_expires_at: str | None = None
    destination_id: str
    intended_route_id: str
    route_version: int
    observation_revision: int
    broad_ambiguity: bool = False
    evidence_quality: Literal["CONFIRMED", "PARTIAL", "DEGRADED", "REVOKED"]
    abstention_reasons: list[str]


class ConfirmationPrompt(Wire):
    leg_index: int = 0
    line: str
    direction: Literal["N", "S"] | None = None
    label: str


class ObservationRejected(Wire):
    event_id: str
    reason: str
    permanent: bool = True


class ObservationAck(Wire):
    accepted: list[str]
    duplicates: list[str]
    rejected: list[ObservationRejected]
    observation_revision: int
    lifecycle: Literal["ACTIVE", "COMPLETED", "STOPPED", "EXPIRED"]
    rider_phase: str | None = None
    monitoring_health: Literal["EVALUATING", "PAUSED", "DEGRADED", "ENDED"] | None = None
    monitoring_reason: str | None = None


class TripState(Wire):
    lifecycle: Literal["ACTIVE", "COMPLETED", "STOPPED", "EXPIRED"] = "ACTIVE"
    rider_phase: str | None = None
    physical_state: str | None = None
    monitoring_health: Literal["EVALUATING", "PAUSED", "DEGRADED", "ENDED"] | None = None
    monitoring_reason: str | None = None
    observation_revision: int | None = None
    monitoring_consent: bool | None = None
    inferred_state: InferredJourneyState | None = None
    confirmation_prompt: ConfirmationPrompt | None = None
    trip_id: str
    reference_id: str
    route_version: int
    state: Literal[
        "AT_ORIGIN", "APPROACHING_STATION", "NEAR_STATION", "WALKING", "WAITING",
        "BOARDING_UNCERTAIN", "POSSIBLY_RIDING", "RIDING", "APPROACHING_TRANSFER",
        "TRANSFERRING", "ON_TRAIN", "DIVERGED", "UNKNOWN", "COMPLETED", "STOPPED", "EXPIRED",
    ]
    waiting_platform: str | None
    shadow: bool
    preview: bool = False
    evaluation_status: Literal["pending", "evaluated", "unavailable"] = "unavailable"
    expires_at: str
    user_action: str | None
    evaluation: Evaluation | None
