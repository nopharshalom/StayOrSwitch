import { Stack, useLocalSearchParams } from 'expo-router';
import { useRef, useState } from 'react';
import { Text, View } from 'react-native';
import { actOnDemoTrip, retryDemoSwitch } from '../demo-trip';
import { demoRecommendation, tripStatus } from '../demo-journey';
import { Bullet, Button, colors, DecisionFlash, Page, styles, SwipeCard, type SwipeDirection } from '../ui';
import { useDemoTrip } from '../use-demo-trip';

const { currentLine, alternativeLine, station, direction } = demoRecommendation;
const blueHeader = {
  headerStyle: { backgroundColor: colors.blue }, headerTintColor: '#fff',
  headerTitleStyle: { color: '#fff' }, contentStyle: { backgroundColor: colors.blue },
};

export default function Recommendation() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { trip, now, loaded, failed, refresh } = useDemoTrip();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const working = useRef(false);
  const current = trip?.id === id ? trip : null;
  const status = current && tripStatus(current, now);
  const expired = current && current.expiresAt <= now && status !== 'STAY';

  async function choose(swiped: SwipeDirection) {
    if (!current || working.current) return false;
    working.current = true;
    setBusy(true);
    setMessage('');
    try {
      await actOnDemoTrip(current.id, swiped === 'left' ? 'STAY' : 'SWITCH');
      return true;
    } catch {
      setMessage('Could not save your decision. Try again.');
      return false;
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

  const unavailable = !loaded || failed || !current || expired || status === 'STOP' || status === 'WAITING';
  const alert = !!message && <Text accessibilityRole="alert" style={[styles.body, styles.onBlue]}>{message}</Text>;

  if (unavailable) {
    return <Page blue>
      <Stack.Screen options={{ title: 'Recommendation', ...blueHeader }} />
      <Text style={[styles.brand, styles.onBlueHeading]}>StayOrSwitch · Demo</Text>
      <Text accessibilityRole="header" style={[styles.heading, styles.onBlueHeading]}>
        {!loaded ? 'Opening recommendation' : failed ? 'Could not open recommendation' :
          expired ? 'This recommendation expired' :
          status === 'WAITING' ? 'Your demo update is coming' : 'This recommendation is no longer available'}
      </Text>
      {alert}
    </Page>;
  }

  const { stayMinutes, switchMinutes } = current.recommendation;

  if (status === 'STAY') {
    return <>
      <Stack.Screen options={{ headerShown: false }} />
      <DecisionFlash line={currentLine} title="Stay!" direction="left"
        subtitle={`Riding the ${currentLine} to Times Square`}
        chip="No more alerts for this delay" chipColor={colors.yellow} chipText={colors.black}>
        <View style={styles.flashPanel}>
          <Text style={styles.body}>
            Return to Google Maps using the app switcher. Your original directions are still yours to follow.
          </Text>
        </View>
      </DecisionFlash>
    </>;
  }

  if (status === 'SWITCH') {
    const handoffFailed = current.handoff === 'failed' || current.handoff === 'claimed';
    return <>
      <Stack.Screen options={{ headerShown: false }} />
      <DecisionFlash line={alternativeLine} title="Switch!" direction="right"
        subtitle={`Taking the ${alternativeLine} at ${station}`}
        chip={`Saves ~${stayMinutes - switchMinutes} min · ${handoffFailed ? 'directions below' : 'updating your route'}`}
        chipColor={colors.green} chipText="#ffffff">
        <View style={styles.flashPanel}>
          <Text style={styles.body}>{current.recommendation.instructions}</Text>
          {handoffFailed && <>
            <Text style={styles.strong}>Google Maps did not confirm opening. Use these directions or try again.</Text>
            <Button label="Retry Google Maps" disabled={busy} onPress={() => void retry(false)} />
            <Button secondary label="Open Google Maps in browser" disabled={busy} onPress={() => void retry(true)} />
          </>}
          {alert}
        </View>
      </DecisionFlash>
    </>;
  }

  return <Page blue>
    <Stack.Screen options={{ title: 'Recommendation', ...blueHeader }} />
    <Text style={styles.swipeHint}>←  Swipe left to stay · Swipe right to switch  →</Text>
    <SwipeCard disabled={busy} onSwipe={choose}>{(swipe) => <View style={styles.alert}>
      <Bullet line={alternativeLine} size={120} style={styles.decoBullet} />
      <View style={styles.alertHeader}>
        <Text style={styles.alertBrand}>StayOrSwitch</Text>
        <Text style={styles.alertMeta}>demo</Text>
      </View>
      <View style={styles.delayTag}>
        <Text style={styles.delayTagText}>{currentLine} DELAYED · SIMULATED SIGNAL PROBLEM</Text>
      </View>
      <Text accessibilityRole="header" style={styles.alertTitle}>
        Take the {alternativeLine} at{'\n'}{station}.
      </Text>
      <View style={styles.routeRow}>
        <Bullet line={currentLine} />
        <Text style={styles.routeArrow}>→</Text>
        <Bullet line={alternativeLine} />
        <Text style={styles.routeText}>{direction}</Text>
      </View>
      <View style={styles.savedBar}>
        <Text style={styles.savedText}>Save ~{stayMinutes - switchMinutes} min</Text>
        <Text style={styles.savedDetail}>{switchMinutes} vs {stayMinutes} min</Text>
      </View>
      <View style={styles.choiceRow}>
        <Button label={`← Stay on ${currentLine}`} color={colors.yellow} textColor={colors.black}
          style={styles.choice} disabled={busy} onPress={() => swipe('left')} />
        <Button label={`Switch to ${alternativeLine} →`} color={colors.purple}
          style={styles.choice} disabled={busy} onPress={() => swipe('right')} />
      </View>
      <Text style={styles.alertNote}>Available for two minutes after the alert</Text>
    </View>}</SwipeCard>
    <Text style={[styles.body, styles.onBlue]}>{current.recommendation.reason}</Text>
    <Text style={[styles.body, styles.onBlue]}>
      Google Maps calculates transit options from {station}. Look for the Manhattan-bound {alternativeLine}.
    </Text>
    {alert}
  </Page>;
}
