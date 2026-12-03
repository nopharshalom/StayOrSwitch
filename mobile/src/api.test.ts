import assert from 'node:assert/strict';
import { test } from 'node:test';
import { validTrip, type Trip } from './api';

test('live trip decoder rejects fixture-shaped data and invalid decisions', () => {
  const trip = { trip_id: 'trip', reference_id: 'a', route_version: 1, state: 'UNKNOWN',
    shadow: false, expires_at: '2026-12-01T12:00:00Z', waiting_platform: null, evaluation: null };
  assert.equal(validTrip(trip), true);
  assert.equal(validTrip({ ...trip, evaluation: { data_mode: 'simulated' } }), false);
  assert.equal(validTrip({ ...trip, state: null }), false);
});

test('TripState supports Milestone 4A inferred_state and confirmation_prompt additively', () => {
  const trip: Trip = {
    lifecycle: 'ACTIVE',
    rider_phase: 'BOARDING_UNCERTAIN',
    physical_state: 'BOARDING_UNCERTAIN',
    monitoring_health: 'PAUSED',
    monitoring_reason: 'ON_TRAIN_COMPARISON_PENDING_4B',
    observation_revision: 2,
    monitoring_consent: true,
    confirmation_prompt: { leg_index: 0, line: '7', direction: 'N', label: 'Boarded the Northbound 7 train?' },
    inferred_state: null,
    trip_id: 't1',
    reference_id: 'r1',
    route_version: 1,
    state: 'BOARDING_UNCERTAIN',
    waiting_platform: null,
    shadow: true,
    preview: false,
    evaluation_status: 'unavailable',
    expires_at: '2026-12-03T20:00:00Z',
    user_action: null,
    evaluation: null,
  };
  assert.equal(validTrip(trip), true);
});
