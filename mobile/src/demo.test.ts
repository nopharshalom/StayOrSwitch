import assert from 'node:assert/strict';
import { test } from 'node:test';
import { demoDecision, scenarios } from './demo';
import { minutes } from './domain';

test('all fixture scenarios and the riding simulation load offline', () => {
  assert.equal(scenarios.length, 15);
  for (let i = 0; i < scenarios.length; i++) assert.ok(demoDecision(i).action);
});

test('canonical decisions keep their meaning and denominators', () => {
  assert.equal(demoDecision(0).action, 'SWITCH');
  assert.equal(minutes(demoDecision(0).seconds), '10 min');
  assert.equal(demoDecision(1).action, 'STAY');
  assert.equal(demoDecision(4).action, 'UNDETERMINED');
  assert.equal(demoDecision(4).seconds, null);
  assert.match(demoDecision(12).reason, /422/);
  assert.equal(demoDecision(14).seconds, 660);
});
