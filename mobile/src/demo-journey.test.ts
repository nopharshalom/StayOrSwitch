import assert from 'node:assert/strict';
import { test } from 'node:test';
import { canAct, demoRecommendation, destination, mapsDirections, origin, transfer, type DemoTrip } from './demo-journey';

test('initial and revised Google Maps links preserve the final destination and transit mode', () => {
  for (const [start, web] of [[origin, false], [transfer, false], [transfer, true]] as const) {
    const url = new URL(mapsDirections(start, destination, web));
    assert.equal(url.protocol, web ? 'https:' : 'comgooglemaps:');
    assert.equal(url.searchParams.get(web ? 'origin' : 'saddr'), start);
    assert.equal(url.searchParams.get(web ? 'destination' : 'daddr'), destination);
    assert.equal(url.searchParams.get(web ? 'travelmode' : 'directionsmode'), 'transit');
  }
});

test('Android directions use the https link with the same endpoints and transit mode', () => {
  for (const start of [origin, transfer]) {
    const url = new URL(mapsDirections(start, destination, false, 'android'));
    assert.equal(url.href, mapsDirections(start, destination, true));
    assert.equal(url.searchParams.get('origin'), start);
    assert.equal(url.searchParams.get('destination'), destination);
    assert.equal(url.searchParams.get('travelmode'), 'transit');
  }
});

test('demo answers require the current trip, an open window and no earlier action', () => {
  const trip: DemoTrip = { id: 'current', origin, destination, recommendation: demoRecommendation, readyAt: 30, expiresAt: 150, scheduled: true, action: null };
  assert.equal(canAct(trip, trip.id, 29), false);
  assert.equal(canAct(trip, trip.id, 30), true);
  assert.equal(canAct(trip, trip.id, 149), true);
  assert.equal(canAct(trip, trip.id, 150), false);
  assert.equal(canAct(trip, 'previous', 50), false);
  for (const action of ['STAY', 'SWITCH', 'STOP'] as const) {
    assert.equal(canAct({ ...trip, action }, trip.id, 50), false);
  }
});
