import type { Advice, Decision } from './domain';

import switchCase from '../../algo/examples/01-switch.json';
import stay from '../../algo/examples/02-stay.json';
import tie from '../../algo/examples/03-tie.json';
import noAlternatives from '../../algo/examples/04-no-alternatives.json';
import partial from '../../algo/examples/05-unmatched-alternative.json';
import stale from '../../algo/examples/06-stale-feed.json';
import missing from '../../algo/examples/07-missing-feed.json';
import unavailableStay from '../../algo/examples/08-infeasible-current.json';
import unavailableAlternative from '../../algo/examples/09-infeasible-alternative.json';
import noReference from '../../algo/examples/10-no-reference.json';
import provider from '../../algo/examples/11-provider-fallback.json';
import partialSwitch from '../../algo/examples/12-partial-switch.json';
import invalid from '../../algo/examples/13-invalid-request.json';
import transfer from '../../algo/examples/14-transfer-switch.json';

const fixtures = [
  switchCase, stay, tie, noAlternatives, partial, stale, missing, unavailableStay,
  unavailableAlternative, noReference, provider, partialSwitch, invalid, transfer,
];

export const scenarios = [...fixtures.map((fixture) => fixture.description), 'Riding simulation · Astoria to Times Square'];

export function demoDecision(index: number): Decision {
  if (index === fixtures.length) {
    return {
      action: 'SWITCH', seconds: 660, stay: 1620, alternative: 960, complete: true,
      instructions: [{ line: '7', station: 'Queensboro Plaza', direction: 'Manhattan', exit: 'Times Square' }],
      reason: 'Simulated signal problem on the N',
    };
  }
  const fixture = fixtures[index];
  if (!('decision' in fixture.response)) {
    return { action: 'UNDETERMINED', seconds: null, stay: null, alternative: null,
      complete: false, instructions: [], reason: `Invalid request · HTTP ${fixture.http_status}` };
  }
  const response = fixture.response;
  const decision = response.decision;
  const alternative = response.itineraries.find((route) => route.id === decision.recommended_itinerary_id);
  const reference = response.itineraries.find((route) => route.id === response.current_itinerary_id);
  const itinerary = fixture.request.itineraries.find((route) => route.id === decision.recommended_itinerary_id);
  return {
    action: decision.action as Advice,
    seconds: decision.estimated_savings_seconds,
    stay: reference?.total_duration_seconds ?? null,
    alternative: decision.action === 'SWITCH' ? alternative?.total_duration_seconds ?? null : null,
    complete: decision.comparison_complete,
    instructions: itinerary?.legs.flatMap((leg) => leg.transit ? [{
      line: leg.transit.route_short_name, station: leg.from.name,
      direction: leg.transit.headsign, exit: leg.to.name,
    }] : []) ?? [],
    reason: decision.reason_codes.map((reason) => reason.toLowerCase().replaceAll('_', ' ')).join(' · '),
  };
}
