import { IosAuthorizationStatus } from 'expo-notifications/build/NotificationPermissions.types';
import * as Notifications from 'expo-notifications';
import * as SecureStore from 'expo-secure-store';
import { requireNativeModule } from 'expo';
import { Linking, Platform } from 'react-native';

import { demoRecommendation, destination, mapsDirections, origin, type DemoTrip } from './demo-journey';

export const demoCategory = 'DEMO_TRIP_DECISION';
const demoStay = 'DEMO_STAY';
const demoSwitch = 'DEMO_SWITCH';
const decisions = requireNativeModule<{
  read(): Promise<string | null>;
  migrate(legacy: string): Promise<void>;
  replace(trip: string): Promise<void>;
  markScheduled(id: string): Promise<void>;
  decide(id: string, action: NonNullable<DemoTrip['action']>): Promise<string | null>;
  retry(id: string, browser: boolean): Promise<void>;
  takeProblem(): Promise<string | null>;
  addListener(event: 'onHandoffProblem', listener: () => void): { remove(): void };
  // Android only. The native host schedules and posts the alert there.
  schedule(id: string): Promise<boolean>;
  exactAlarmsAllowed(): Promise<boolean>;
  openExactAlarmSettings(): Promise<void>;
  openMaps(url: string, browser: boolean): Promise<void>;
}>('DemoDecisions');
const android = Platform.OS === 'android';
const storageKey = 'consumer-demo-trip-v1';

export function openDirections(from: string, to: string, web = false) {
  const url = mapsDirections(from, to, web, Platform.OS);
  return android ? decisions.openMaps(url, web) : Linking.openURL(url);
}

/** Android 14+ may deliver the demo alert late unless the user allows Alarms & reminders. */
export const demoAlarmsExact = () => android ? decisions.exactAlarmsAllowed() : Promise.resolve(true);
export const openDemoAlarmSettings = () => decisions.openExactAlarmSettings();

let migration: Promise<void> | undefined;
function migrateTrip() {
  migration ??= (async () => {
    if (await decisions.read()) return;
    const legacy = await SecureStore.getItemAsync(storageKey);
    if (legacy) {
      await decisions.migrate(legacy);
      await SecureStore.deleteItemAsync(storageKey);
    }
  })().catch((error) => {
    migration = undefined;
    throw error;
  });
  return migration;
}

export async function readTrip(): Promise<DemoTrip | null> {
  await migrateTrip();
  const stored = await decisions.read();
  return stored ? JSON.parse(stored) as DemoTrip : null;
}

export const retryDemoSwitch = (id: string, browser: boolean) => decisions.retry(id, browser);

export function watchDemoHandoffProblems(callback: (id: string) => void) {
  async function check() {
    const id = await decisions.takeProblem();
    if (id) callback(id);
  }
  const subscription = decisions.addListener('onHandoffProblem', () => void check());
  void check();
  return subscription;
}

let pending: Promise<unknown> = Promise.resolve();

function serialize<T>(operation: () => Promise<T>): Promise<T> {
  const result = pending.then(operation);
  pending = result.catch(() => {});
  return result;
}

export function startDemoTrip(handoff?: (trip: DemoTrip) => Promise<unknown>) {
  return serialize(async () => {
    await migrateTrip();

    const permission = await Notifications.getPermissionsAsync();
    const undetermined = permission.ios
      ? permission.ios.status === IosAuthorizationStatus.NOT_DETERMINED
      : !permission.granted;
    const current = undetermined && permission.canAskAgain
      ? await Notifications.requestPermissionsAsync() : permission;
    const allowed = current.granted ||
      current.ios?.status === IosAuthorizationStatus.PROVISIONAL ||
      current.ios?.status === IosAuthorizationStatus.EPHEMERAL;
    const readyAt = Date.now() + 30_000;
    const trip: DemoTrip = {
      id: `demo-${readyAt}-${Math.random().toString(36).slice(2)}`,
      recommendationId: `demo-recommendation-${readyAt}`,
      revision: 1,
      origin, destination, recommendation: demoRecommendation, readyAt, expiresAt: readyAt + 120_000, scheduled: false, action: null,
    };
    await decisions.replace(JSON.stringify(trip));
    try {
      if (allowed && android) {
        await decisions.schedule(trip.id);
        trip.scheduled = true;
        await decisions.markScheduled(trip.id);
      } else if (allowed) {
        await Notifications.setNotificationCategoryAsync(demoCategory, [
          { identifier: demoStay, buttonTitle: 'Stay on N', options: { opensAppToForeground: false } },
          { identifier: demoSwitch, buttonTitle: 'Switch to 7', options: { opensAppToForeground: true } },
        ]);
        await Notifications.scheduleNotificationAsync({
          identifier: trip.id,
          content: {
            title: trip.recommendation.headline,
            body: `Demo · ${trip.recommendation.alert}`,
            categoryIdentifier: demoCategory,
            data: {
              schema: 1, tripId: trip.id, recommendationId: trip.recommendationId, revision: trip.revision,
              expiresAt: trip.expiresAt, destination: trip.destination, ...demoRecommendation,
            },
            sound: 'default',
          },
          trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: readyAt },
        });
        trip.scheduled = true;
        await decisions.markScheduled(trip.id);
      }
      if (handoff) await handoff(trip);
      return trip;
    } catch (error) {
      await decisions.decide(trip.id, 'STOP');
      throw error;
    }
  });
}

export function actOnDemoTrip(id: string, action: NonNullable<DemoTrip['action']>) {
  return serialize(async () => {
    await migrateTrip();
    const updated = await decisions.decide(id, action);
    return updated ? JSON.parse(updated) as DemoTrip : null;
  });
}
