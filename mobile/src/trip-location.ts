import { requireOptionalNativeModule } from 'expo';
import type { Trip } from './api';

export type TripLocationStatus = {
  activeTripId: string | null;
  collecting: boolean;
  bufferedCount: number;
  permissionRevoked: boolean;
  coverageGapPending: boolean;
  pendingStopTripIds: string[];
  lastError: string | null;
};

type NativeTripLocation = {
  requestWhenInUseAsync(): Promise<boolean>;
  startSession(argsJson: string): Promise<string>;
  stopSession(tripId: string, serverConfirmed: boolean): Promise<string>;
  markServerStopConfirmed(tripId: string): Promise<void>;
  reconcileTripState(tripId: string, lifecycle: string, routeVersion: number, expiresAt: number): Promise<string>;
  flushPending(): Promise<void>;
  getStatus(): Promise<string>;
  addListener(event: 'onStatusChanged', listener: (payload: { snapshot: string }) => void): { remove(): void };
};

const nativeModule = requireOptionalNativeModule<NativeTripLocation>('TripLocation');

export async function requestTripLocationPermission(): Promise<boolean> {
  if (!nativeModule) return false;
  return nativeModule.requestWhenInUseAsync();
}

export async function startNativeTripLocation(args: {
  tripId: string;
  routeVersion: number;
  apiBaseUrl: string;
  token: string;
  expiresAtIso: string;
}): Promise<TripLocationStatus | null> {
  if (!nativeModule) return null;
  const expiresAt = Date.parse(args.expiresAtIso) / 1000;
  const raw = await nativeModule.startSession(JSON.stringify({
    tripId: args.tripId,
    routeVersion: args.routeVersion,
    apiBaseUrl: args.apiBaseUrl,
    token: args.token,
    expiresAt,
  }));
  return JSON.parse(raw) as TripLocationStatus;
}

export async function stopNativeTripLocation(tripId: string, serverConfirmed: boolean): Promise<TripLocationStatus | null> {
  if (!nativeModule) return null;
  const raw = await nativeModule.stopSession(tripId, serverConfirmed);
  return JSON.parse(raw) as TripLocationStatus;
}

export async function markServerStopConfirmed(tripId: string): Promise<void> {
  if (!nativeModule) return;
  await nativeModule.markServerStopConfirmed(tripId);
}

export async function reconcileNativeTripState(trip: Trip): Promise<TripLocationStatus | null> {
  if (!nativeModule) return null;
  const expiresAt = Date.parse(trip.expires_at) / 1000;
  const raw = await nativeModule.reconcileTripState(trip.trip_id, trip.lifecycle, trip.route_version, expiresAt);
  return JSON.parse(raw) as TripLocationStatus;
}

export async function getNativeTripLocationStatus(): Promise<TripLocationStatus | null> {
  if (!nativeModule) return null;
  return JSON.parse(await nativeModule.getStatus()) as TripLocationStatus;
}

export function watchNativeLocationStatus(listener: (status: TripLocationStatus) => void): { remove(): void } {
  if (!nativeModule) return { remove() {} };
  return nativeModule.addListener('onStatusChanged', (payload) => {
    try {
      listener(JSON.parse(payload.snapshot) as TripLocationStatus);
    } catch {
      // Ignore malformed native status notifications.
    }
  });
}
