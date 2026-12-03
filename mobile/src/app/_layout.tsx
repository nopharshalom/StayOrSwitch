import { Stack, usePathname, useRootNavigationState, useRouter } from 'expo-router';
import * as Notifications from 'expo-notifications';
import { useEffect, useRef } from 'react';
import { liveConfigured } from '../api';
import { demoCategory, watchDemoHandoffProblems } from '../demo-trip';

Notifications.setNotificationHandler({
  handleNotification: async (notification) => {
    const demo = notification.request.content.categoryIdentifier === demoCategory;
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
  return <Stack screenOptions={{ headerBackTitle: 'Home', headerTintColor: '#262b28',
    contentStyle: { backgroundColor: '#f7f6f2' }, headerStyle: { backgroundColor: '#f7f6f2' } }} />;
}
