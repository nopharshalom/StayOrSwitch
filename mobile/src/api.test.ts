import assert from 'node:assert/strict';
import { test } from 'node:test';
import { validTrip } from './api';

test('live trip decoder rejects fixture-shaped data and invalid decisions', () => {
  const trip = { trip_id: 'trip', reference_id: 'a', route_version: 1, state: 'UNKNOWN',
    shadow: false, expires_at: '2026-12-01T12:00:00Z', waiting_platform: null, evaluation: null };
  assert.equal(validTrip(trip), true);
  assert.equal(validTrip({ ...trip, evaluation: { data_mode: 'simulated' } }), false);
  assert.equal(validTrip({ ...trip, state: null }), false);
});
