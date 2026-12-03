import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { AppState } from 'react-native';
import { readTrip } from './demo-trip';
import type { DemoTrip } from './demo-journey';

export function useDemoTrip() {
  const [trip, setTrip] = useState<DemoTrip | null>(null);
  const [now, setNow] = useState(Date.now);
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const refresh = useCallback(async () => {
    try {
      setTrip(await readTrip());
      setNow(Date.now());
      setFailed(false);
    } catch {
      setFailed(true);
    } finally {
      setLoaded(true);
    }
  }, []);

  useFocusEffect(useCallback(() => {
    void refresh();
    const listener = AppState.addEventListener('change', (state) => {
      if (state === 'active') void refresh();
    });
    return () => listener.remove();
  }, [refresh]));

  useEffect(() => {
    if (!trip || (trip.action && trip.action !== 'SWITCH')) return;
    const next = [trip.readyAt, trip.expiresAt].find((time) => time > now);
    if (next === undefined) return;
    // Only refresh visible UI. The native host owns the scheduled notification.
    const timer = setTimeout(() => setNow(Date.now()), Math.max(0, next - Date.now()) + 10);
    return () => clearTimeout(timer);
  }, [trip, now]);

  return { trip, now, loaded, failed, refresh };
}
