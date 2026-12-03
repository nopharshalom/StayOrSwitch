import type { components } from './contract.generated';
import type { Decision } from './domain';

export type Candidate = components['schemas']['Candidate'];
export type CandidateSet = components['schemas']['Candidates'];
export type Trip = components['schemas']['TripState'];
export type ObservationAck = components['schemas']['ObservationAck'];
export type ConfirmationPrompt = components['schemas']['ConfirmationPrompt'];

export const apiBaseUrl = process.env.EXPO_PUBLIC_STAYORSWITCH_API_URL?.replace(/\/$/, '') ?? '';
const base = apiBaseUrl;
export const liveConfigured = !!base;

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function instructions(value: unknown) {
  return Array.isArray(value) && value.every((leg) => record(leg)
    && typeof leg.line === 'string' && typeof leg.station === 'string'
    && (leg.direction === null || typeof leg.direction === 'string') && typeof leg.exit === 'string');
}

function duration(value: unknown) {
  return value === null || (typeof value === 'number' && Number.isFinite(value) && value >= 0);
}

export function validTrip(value: unknown): value is Trip {
  if (!record(value) || typeof value.trip_id !== 'string' || typeof value.reference_id !== 'string'
      || !Number.isInteger(value.route_version) || typeof value.state !== 'string' || typeof value.shadow !== 'boolean'
      || typeof value.expires_at !== 'string'
      || (value.waiting_platform !== null && typeof value.waiting_platform !== 'string')) return false;
  const evaluation = value.evaluation;
  if (evaluation === null) return true;
  if (!record(evaluation) || evaluation.data_mode !== 'live'
      || evaluation.trip_id !== value.trip_id || evaluation.route_version !== value.route_version
      || evaluation.reference_id !== value.reference_id
      || typeof evaluation.expires_at !== 'string' || !Number.isFinite(Date.parse(evaluation.expires_at))
      || typeof evaluation.cutoff !== 'string' || !Number.isFinite(Date.parse(evaluation.cutoff))
      || (evaluation.recommendation_id !== null && typeof evaluation.recommendation_id !== 'string')
      || !record(evaluation.estimates_seconds) || !Object.values(evaluation.estimates_seconds).every(duration)
      || !record(evaluation.comparison) || typeof evaluation.comparison.comparison_complete !== 'boolean'
      || (evaluation.instructions !== null && !instructions(evaluation.instructions))) return false;
  const advice = evaluation.advice;
  return record(advice) && ['STAY', 'SWITCH', 'MONITOR', 'UNDETERMINED'].some((item) => item === advice.action)
    && (advice.route_id === null || typeof advice.route_id === 'string') && typeof advice.basis === 'string'
    && duration(advice.estimated_savings_seconds);
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export async function api<T>(credential: string, path: string, method = 'GET', body?: object, signal?: AbortSignal): Promise<T> {
  if (!base || !base.startsWith('https://')) throw new Error('A secure service URL is required.');
  const result = await fetch(base + path, {
    method, signal, headers: { Authorization: `Bearer ${credential}`, 'Content-Type': 'application/json',
      'X-StayOrSwitch-Client': 'mobile' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!result.ok) {
    const message = ({ 401: 'Check your pilot access.', 409: 'This request is no longer current.',
      410: 'These routes have expired.', 429: 'Too many requests. Try again shortly.',
      503: 'The provider is unavailable. Try again shortly.' } as Record<number, string>)[result.status];
    throw new ApiError(result.status, message ?? 'The trip service could not complete that request.');
  }
  const value: unknown = await result.json();
  if (path.startsWith('/v2/trips') && !validTrip(value)) throw new Error('The trip response was unusable.');
  if (path === '/v2/candidates' && (!record(value)
    || (value.candidate_set_id !== null && typeof value.candidate_set_id !== 'string')
    || !Array.isArray(value.routes) || !value.routes.every((route) => record(route)
      && typeof route.id === 'string' && instructions(route.instructions)))) {
    throw new Error('The candidate response was unusable.');
  }
  return value as T;
}

export function liveDecision(trip: Trip): Decision | null {
  const evaluation = trip.evaluation;
  if (!evaluation || !evaluation.advice || !evaluation.estimates_seconds || !evaluation.comparison) return null;
  const advice = evaluation.advice;
  return {
    action: advice.action, seconds: advice.estimated_savings_seconds,
    stay: evaluation.estimates_seconds[trip.reference_id] ?? null,
    alternative: advice.route_id && advice.route_id !== trip.reference_id
      ? evaluation.estimates_seconds[advice.route_id] ?? null : null,
    complete: evaluation.comparison.comparison_complete,
    reason: ({
      STRICT: 'Based on current train forecasts and service information.',
      COMPARED_AVAILABLE: 'Based on the routes with usable timing.',
      MODEL_AND_RAW_TIMING: 'Raw and historically adjusted forecasts favor this route.',
      ONLY_STAY_TIMED: 'Only your selected route has a usable ETA.',
      SWITCH_NOT_CORROBORATED: 'The forecasts disagree on switching.',
      NO_USABLE_STAY_ETA: 'Your selected route has no usable ETA.',
    } as Record<string, string>)[advice.basis] ?? 'Route evidence is limited.',
    instructions: evaluation.instructions ?? [],
  };
}
