import Constants from 'expo-constants';
import { requireOptionalNativeModule } from 'expo-modules-core';
import * as Notifications from 'expo-notifications';

export const controlledCategory = 'SOS_CONTROLLED_DECISION_V1';
export const controlledEnvironment = Constants.expoConfig?.extra?.controlledAPNsEnvironment as string | null | undefined;

export const controlled = requireOptionalNativeModule<{
  addListener(event: 'onControlledProblem', listener: () => void): { remove(): void };
  takeControlledProblem(): Promise<boolean>;
  enrollControlled(base: string, bearer: string, device: string | null, environment: string): Promise<void>;
  readControlled(): Promise<string | null>;
  stopControlled(revoke: boolean): Promise<void>;
  chooseControlled(action: 'STAY' | 'SWITCH'): Promise<void>;
  retryControlled(browser: boolean): Promise<void>;
  refreshControlledRegistration(token: string, environment: string): Promise<void>;
}>('DemoDecisions');

export async function registerControlledCategory() {
  await Notifications.setNotificationCategoryAsync(controlledCategory, [
    { identifier: 'SOS_CONTROLLED_STAY', buttonTitle: 'Stay', options: { opensAppToForeground: false, isAuthenticationRequired: true } },
    { identifier: 'SOS_CONTROLLED_SWITCH', buttonTitle: 'Switch', options: { opensAppToForeground: true, isAuthenticationRequired: true } },
  ]);
}
