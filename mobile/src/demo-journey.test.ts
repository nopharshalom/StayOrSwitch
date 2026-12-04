import assert from 'node:assert/strict';
import { test } from 'node:test';
import { canAct, demoActionWindowMs, demoDelaySeconds, demoRecommendation, destination, mapsDirections, origin, transfer, type DemoTrip } from './demo-journey';

test('initial and revised Google Maps links preserve the final destination and transit mode', () => {
  for (const [start, web] of [[origin, false], [transfer, false], [transfer, true]] as const) {
    const url = new URL(mapsDirections(start, destination, web));
    assert.equal(url.protocol, web ? 'https:' : 'comgooglemaps:');
    assert.equal(url.searchParams.get(web ? 'origin' : 'saddr'), start);
    assert.equal(url.searchParams.get(web ? 'destination' : 'daddr'), destination);
    assert.equal(url.searchParams.get(web ? 'travelmode' : 'directionsmode'), 'transit');
  }
});

test('demo answers require the current trip, an open window and no earlier action', () => {
  const readyAt = demoDelaySeconds * 1_000;
  assert.equal(readyAt, 10_000);
  const expiresAt = readyAt + demoActionWindowMs;
  assert.equal(expiresAt, 130_000);
  const trip: DemoTrip = { id: 'current', origin, destination, recommendation: demoRecommendation,
    readyAt, expiresAt, scheduled: true, action: null };
  assert.equal(canAct(trip, trip.id, readyAt - 1), false);
  assert.equal(canAct(trip, trip.id, readyAt), true);
  assert.equal(canAct(trip, trip.id, expiresAt - 1), true);
  assert.equal(canAct(trip, trip.id, expiresAt), false);
  assert.equal(canAct(trip, 'previous', readyAt), false);
  for (const action of ['STAY', 'SWITCH', 'STOP'] as const) {
    assert.equal(canAct({ ...trip, action }, trip.id, readyAt), false);
  }
});
