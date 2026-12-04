import { Stack, usePathname, useRootNavigationState, useRouter } from 'expo-router';
import * as Notifications from 'expo-notifications';
import { useEffect, useRef } from 'react';
import { AppState } from 'react-native';
import { controlled, controlledCategory, controlledEnvironment, registerControlledCategory } from '../controlled';
import { liveConfigured } from '../api';
import { demoCategory, watchDemoHandoffProblems } from '../demo-trip';

Notifications.setNotificationHandler({
  handleNotification: async (notification) => {
    const demo = [demoCategory, controlledCategory].includes(notification.request.content.categoryIdentifier ?? "");
    return { shouldShowBanner: demo, shouldShowList: demo, shouldPlaySound: demo, shouldSetBadge: false };
  },
});

export default function Layout() {
  const router = useRouter();
  const pathname = usePathname();
  const rootKey = useRootNavigationState()?.key;
  const handledDemo = useRef<string | null>(null);
  useEffect(() => {
    if (!rootKey) return;
    function openDemo(response: Notifications.NotificationResponse) {
      const request = response.notification.request;
      const id = request.content.data?.tripId;
      if (response.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER ||
          request.content.categoryIdentifier !== demoCategory || typeof id !== 'string' ||
          handledDemo.current === request.identifier) return;
      handledDemo.current = request.identifier;
      router.navigate({ pathname: '/recommendation', params: { id } });
      Notifications.clearLastNotificationResponse();
    }
    const subscription = Notifications.addNotificationResponseReceivedListener(openDemo);
    const previous = Notifications.getLastNotificationResponse();
    if (previous) openDemo(previous);
    const problems = watchDemoHandoffProblems((id) =>
      router.navigate({ pathname: '/recommendation', params: { id } }));
    return () => { subscription.remove(); problems.remove(); };
  }, [rootKey, router]);

  useEffect(() => {
    if (!liveConfigured || pathname === '/live') return;
    function open(response: Notifications.NotificationResponse) {
      if (response.notification.request.content.categoryIdentifier === 'TRIP_DECISION') {
        router.push('/live');
      }
    }
    const previous = Notifications.getLastNotificationResponse();
    if (previous) open(previous);
    const subscription = Notifications.addNotificationResponseReceivedListener(open);
    return () => subscription.remove();
  }, [pathname, router]);
  useEffect(() => {
    if (!rootKey) return;
    const open = (response: Notifications.NotificationResponse) => {
      if (response.actionIdentifier === Notifications.DEFAULT_ACTION_IDENTIFIER &&
          response.notification.request.content.categoryIdentifier === controlledCategory) {
        Notifications.clearLastNotificationResponse();
        router.navigate('/controlled');
      }
    };
    const observer = Notifications.addNotificationResponseReceivedListener(open);
    const previous = Notifications.getLastNotificationResponse();
    if (previous) open(previous);
    const check = () => {
      void controlled?.takeControlledProblem().then(problem => {
        if (problem) router.navigate('/controlled');
      }).catch(() => {});
    };
    const recovery = controlled?.addListener('onControlledProblem', check);
    check();
    void registerControlledCategory().catch(() => {});
    return () => { observer.remove(); recovery?.remove(); };
  }, [rootKey, router]);

  useEffect(() => {
    const environment = controlledEnvironment;
    if (!environment || !controlled) return;
    const native = controlled;
    async function refresh() {
      const saved = await native.readControlled();
      if (!saved) return;
      const session = JSON.parse(saved);
      if (session.stopped || session.expires <= Date.now() / 1000) return;
      if (!(await Notifications.getPermissionsAsync()).granted) {
        await native.stopControlled(true);
        return;
      }
      await native.refreshControlledRegistration(String((await Notifications.getDevicePushTokenAsync()).data), environment!);
    }
    void refresh().catch(() => {});
    const foreground = AppState.addEventListener('change', state => {
      if (state === 'active') void refresh().catch(() => {});
    });
    const rotation = Notifications.addPushTokenListener(token => {
      void native.refreshControlledRegistration(String(token.data), environment).catch(() => {});
    });
    return () => { foreground.remove(); rotation.remove(); };
  }, []);
  return <Stack screenOptions={{ headerBackTitle: 'Home', headerTintColor: '#262b28',
    contentStyle: { backgroundColor: '#f7f6f2' }, headerStyle: { backgroundColor: '#f7f6f2' } }} />;
}
