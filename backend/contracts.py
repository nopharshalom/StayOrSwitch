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


class TripState(Wire):
    lifecycle: Literal["ACTIVE", "COMPLETED", "STOPPED", "EXPIRED"] = "ACTIVE"
    rider_phase: str | None = None
    monitoring_health: Literal["EVALUATING", "PAUSED", "DEGRADED", "ENDED"] | None = None
    monitoring_reason: str | None = None
    observation_revision: int | None = None
    trip_id: str
    reference_id: str
    route_version: int
    state: Literal["AT_ORIGIN", "WALKING", "WAITING", "ON_TRAIN", "UNKNOWN", "COMPLETED", "STOPPED", "EXPIRED"]
    waiting_platform: str | None
    shadow: bool
    preview: bool = False
    evaluation_status: Literal["pending", "evaluated", "unavailable"] = "unavailable"
    expires_at: str
    user_action: str | None
    evaluation: Evaluation | None
