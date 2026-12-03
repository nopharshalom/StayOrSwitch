import { Stack, useLocalSearchParams } from 'expo-router';
import { useRef, useState } from 'react';
import { Text, View } from 'react-native';
import { actOnDemoTrip, retryDemoSwitch } from '../demo-trip';
import { tripStatus } from '../demo-journey';
import { Button, Page, styles } from '../ui';
import { useDemoTrip } from '../use-demo-trip';

export default function Recommendation() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { trip, now, loaded, failed, refresh } = useDemoTrip();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const working = useRef(false);
  const current = trip?.id === id ? trip : null;
  const status = current && tripStatus(current, now);
  const expired = current && current.expiresAt <= now && status !== 'STAY';

  async function choose(action: 'STAY' | 'SWITCH') {
    if (!current || working.current) return;
    working.current = true;
    setBusy(true);
    setMessage('');
    try {
      await actOnDemoTrip(current.id, action);
    } catch {
      setMessage('Could not save your decision. Try again.');
    } finally {
      await refresh();
      working.current = false;
      setBusy(false);
    }
  }

  async function retry(web: boolean) {
    if (!current || Date.now() >= current.expiresAt || working.current) return;
    working.current = true;
    setBusy(true);
    setMessage('');
    try {
      await retryDemoSwitch(current.id, web);
      await refresh();
    } catch {
      setMessage('Could not open Google Maps. Use the directions above.');
    } finally {
      working.current = false;
      setBusy(false);
    }
  }

  return <Page>
    <Stack.Screen options={{ title: 'Recommendation' }} />
    <Text style={styles.brand}>StayOrSwitch · Demo</Text>
    {!loaded || failed || !current || expired || status === 'STOP' || status === 'WAITING' ? (
      <Text accessibilityRole="header" style={styles.heading}>
        {!loaded ? 'Opening recommendation' : failed ? 'Could not open recommendation' :
          expired ? 'This recommendation expired' :
          status === 'WAITING' ? 'Your demo update is coming' : 'This recommendation is no longer available'}
      </Text>
    ) : <>
      <Text accessibilityRole="header" style={styles.heading}>
        {status === 'STAY' ? 'Keeping your N route' :
          status === 'SWITCH' ? 'Switch accepted' : current.recommendation.headline}
      </Text>
      {status === 'STAY' ? <Text style={styles.body}>
        Return to Google Maps using the app switcher. Your original directions are still yours to follow.
      </Text> : <>
        <Text style={styles.body}>{current.recommendation.reason}</Text>
        <View style={styles.card}>
          <Text style={styles.saving}>Save about {current.recommendation.stayMinutes - current.recommendation.switchMinutes} min</Text>
          <View style={styles.brandRow}>
            <Text accessibilityLabel="N train" style={[styles.lineBadge, styles.nLine]}>N</Text>
            <Text style={styles.legText}>Stay · {current.recommendation.stayMinutes} min remaining</Text>
          </View>
          <View style={styles.brandRow}>
            <Text accessibilityLabel="7 train" style={[styles.lineBadge, styles.sevenLine]}>7</Text>
            <Text style={styles.legText}>Switch · {current.recommendation.switchMinutes} min remaining</Text>
          </View>
          <Text style={styles.strong}>Transfer at Queensboro Plaza</Text>
          <Text style={styles.body}>{current.recommendation.instructions}</Text>
        </View>
        <Text style={styles.body}>Google Maps calculates transit options from Queensboro Plaza. Look for the Manhattan-bound 7.</Text>
        {status === 'READY' && <>
          <Text style={styles.body}>This demo recommendation is available for two minutes after the alert.</Text>
          <Button label="Switch to 7" disabled={busy} onPress={() => void choose('SWITCH')} />
          <Button secondary label="Stay on N" disabled={busy} onPress={() => void choose('STAY')} />
        </>}
        {status === 'SWITCH' && (current.handoff === 'failed' || current.handoff === 'claimed') && <>
          <Text style={styles.body}>Google Maps did not confirm opening. Keep the directions above or try again.</Text>
          <Button label="Retry Google Maps" disabled={busy} onPress={() => void retry(false)} />
          <Button secondary label="Open Google Maps in browser" disabled={busy} onPress={() => void retry(true)} />
        </>}
      </>}
    </>}
    {!!message && <Text accessibilityRole="alert" style={styles.body}>{message}</Text>}
  </Page>;
}
