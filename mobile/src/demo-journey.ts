export const destination = 'Times Square–42 St, Manhattan, NY';
export const origin = 'Astoria Blvd subway station, Queens, NY';
export const transfer = 'Queensboro Plaza subway station, Queens, NY';

export const demoRecommendation = {
  headline: 'Switch to the 7 at Queensboro Plaza',
  alert: 'N delays ahead. Save about 11 minutes.',
  reason: 'A simulated signal problem is delaying the N toward Manhattan.',
  transferOrigin: transfer,
  instructions: 'Stay on the N until Queensboro Plaza. Take the 7 toward Manhattan (34 St–Hudson Yards) to Times Square–42 St.',
  currentLine: 'N',
  alternativeLine: '7',
  station: 'Queensboro Plaza',
  direction: 'Toward Manhattan · 34 St–Hudson Yards',
  stayMinutes: 27,
  switchMinutes: 16,
};

export type DemoTrip = {
  id: string;
  origin: string;
  destination: string;
  recommendation: Pick<typeof demoRecommendation,
    'headline' | 'alert' | 'reason' | 'transferOrigin' | 'instructions' | 'stayMinutes' | 'switchMinutes'>;
  recommendationId?: string;
  revision?: number;
  handoff?: 'pending' | 'claimed' | 'opened' | 'failed';
  readyAt: number;
  expiresAt: number;
  scheduled: boolean;
  action: 'STAY' | 'SWITCH' | 'STOP' | null;
};

export function tripStatus(trip: DemoTrip, now = Date.now()) {
  if (trip.action) return trip.action;
  if (now >= trip.expiresAt) return 'EXPIRED';
  return now >= trip.readyAt ? 'READY' : 'WAITING';
}

// The comgooglemaps scheme exists only on iOS. Android opens the https link in the Maps app.
export function mapsDirections(from: string, to: string, web = false, platform = 'ios') {
  const start = encodeURIComponent(from);
  const end = encodeURIComponent(to);
  return web || platform === 'android'
    ? `https://www.google.com/maps/dir/?api=1&origin=${start}&destination=${end}&travelmode=transit`
    : `comgooglemaps://?saddr=${start}&daddr=${end}&directionsmode=transit`;
}

export function canAct(trip: DemoTrip, id: string, now: number) {
  return trip.id === id && tripStatus(trip, now) === 'READY';
}
