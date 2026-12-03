import { Inter_400Regular, Inter_600SemiBold, Inter_700Bold } from '@expo-google-fonts/inter';
import { SofiaSansCondensed_900Black } from '@expo-google-fonts/sofia-sans-condensed';
import { useFonts } from 'expo-font';
import { Stack, usePathname, useRootNavigationState, useRouter } from 'expo-router';
import * as Notifications from 'expo-notifications';
import * as SplashScreen from 'expo-splash-screen';
import { useEffect, useRef } from 'react';
import { liveConfigured } from '../api';
import { demoCategory, watchDemoHandoffProblems } from '../demo-trip';
import { colors, fonts } from '../ui';

Notifications.setNotificationHandler({
  handleNotification: async (notification) => {
    const demo = notification.request.content.categoryIdentifier === demoCategory;
    return { shouldShowBanner: demo, shouldShowList: demo, shouldPlaySound: demo, shouldSetBadge: false };
  },
});

// Keep the splash only until the bundled fonts load; no artificial delay.
void SplashScreen.preventAutoHideAsync().catch(() => {});

export default function Layout() {
  const [fontsLoaded, fontError] = useFonts({
    SofiaSansCondensed_900Black, Inter_400Regular, Inter_600SemiBold, Inter_700Bold,
  });
  const fontsReady = fontsLoaded || !!fontError;
  useEffect(() => {
    if (fontsReady) void SplashScreen.hideAsync().catch(() => {});
  }, [fontsReady]);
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
  // Fonts are bundled, so this only spans the first frames after launch.
  if (!fontsReady) return null;
  return <Stack screenOptions={{ headerBackTitle: 'Home', headerTintColor: colors.ink, headerShadowVisible: false,
    headerTitleStyle: { fontFamily: fonts.semibold },
    contentStyle: { backgroundColor: colors.page }, headerStyle: { backgroundColor: colors.page } }} />;
}
