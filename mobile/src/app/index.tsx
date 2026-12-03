import { router, Stack, useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState, type ComponentRef } from 'react';
import { Image, Keyboard, Pressable, Text, TextInput, View } from 'react-native';
import * as SecureStore from 'expo-secure-store';
import { LiveJourney } from '../live-journey';
import { liveConfigured } from '../api';
import { actOnDemoTrip, demoAlarmsExact, openDemoAlarmSettings, openDirections, startDemoTrip } from '../demo-trip';
import { tripStatus } from '../demo-journey';
import { internalTools } from '../internal';
import { useDemoTrip } from '../use-demo-trip';
import { Bullet, Button, Page, styles } from '../ui';

const destinationLabel = 'Times Square–42 St';

export default function Home() {
  const [demo, setDemo] = useState(!liveConfigured);
  const [credential, setCredential] = useState('');
  const [tokenReady, setTokenReady] = useState(false);
  useFocusEffect(useCallback(() => {
    if (!liveConfigured) return;
    SecureStore.getItemAsync('pilot-credential').then(token => setCredential(token ?? ''))
      .catch(() => setCredential('')).finally(() => setTokenReady(true));
  }, []));
  if (demo) return <DemoHome showLive={liveConfigured ? () => setDemo(false) : undefined} />;
  return <LiveJourney credential={credential} tokenReady={tokenReady} onDemo={() => setDemo(true)} onCredential={setCredential} />;
}

function DemoHome({ showLive }: { showLive?: () => void }) {
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState(false);
  const [busy, setBusy] = useState(false);
  const working = useRef(false);
  const destinationInput = useRef<ComponentRef<typeof TextInput>>(null);
  const [mapsUnavailable, setMapsUnavailable] = useState(false);
  const [message, setMessage] = useState('');
  const [lateAlarm, setLateAlarm] = useState(false);
  const { trip, now, loaded, failed, refresh } = useDemoTrip();
  const status = trip && tripStatus(trip, now);
  const active = status === 'WAITING' || status === 'READY';
  const match = ['times square', 'times sq', '42 st'].some((alias) => alias.includes(query.trim().toLowerCase()));

  function selectDestination() {
    setQuery(destinationLabel);
    setSelected(true);
    destinationInput.current?.blur();
    Keyboard.dismiss();
  }

  async function start(mode: 'app' | 'browser' | 'here') {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setMessage('');
    setMapsUnavailable(false);
    try {
      const started = await startDemoTrip(mode === 'here' ? undefined : async (current) => {
        try {
          await openDirections(current.origin, current.destination, mode === 'browser');
        } catch {
          setMapsUnavailable(true);
          throw new Error('Google Maps could not open.');
        }
      });
      if (!started.scheduled) setMessage('Notifications are off. Return here after 30 seconds to review the update.');
      else setLateAlarm(!await demoAlarmsExact().catch(() => true));
    } catch (error) {
      setMessage(error instanceof Error && error.message === 'Google Maps could not open.'
        ? error.message : 'The demo could not start. Try again.');
    } finally {
      await refresh();
      working.current = false;
      setBusy(false);
    }
  }

  async function stop(id: string) {
    try {
      await actOnDemoTrip(id, 'STOP');
      setMessage('');
      await refresh();
    } catch {
      setMessage('Could not stop the demo. Try again.');
    }
  }

  return <Page adjustForKeyboard>
    <Stack.Screen options={{ headerShown: false }} />
    <View style={styles.brandRow}>
      <Image accessible={false} source={require('../../assets/branding/app-icon.png')} style={{ width: 40, height: 40, borderRadius: 12 }} />
      <Text style={styles.brand}>StayOrSwitch</Text>
    </View>
    <Text accessibilityLiveRegion="polite" style={styles.status}>
      {'●  '}{!loaded ? 'Checking demo status' : failed ? 'Demo unavailable' :
        status === 'READY' ? 'Demo update ready' : active ? 'Demo in progress' : 'Demo ready'}
    </Text>
    <Text accessibilityRole="header" style={[styles.title, styles.homeTitle]}>
      Stay in <Text style={styles.accent}>Google Maps.</Text>{'\n'}We’ll tell you when to switch.
    </Text>
    <Text style={styles.body}>One clear alert. Only when another route gets you there meaningfully faster.</Text>
    <View style={styles.card}>
      <Text style={styles.label}>SIMULATED TRANSIT CONDITIONS</Text>
      {active && trip && <>
        <Text style={styles.strong}>Astoria Blvd to Times Square–42 St</Text>
        {!trip.scheduled && <Text style={styles.body}>Open StayOrSwitch to review updates.</Text>}
        {status === 'READY' && <Button label="View recommendation"
          onPress={() => router.navigate({ pathname: '/recommendation', params: { id: trip.id } })} />}
        <Button secondary label="Stop demo" onPress={() => void stop(trip.id)} />
      </>}
    </View>
    {status === 'SWITCH' && trip && now < trip.expiresAt &&
      (trip.handoff === 'failed' || trip.handoff === 'claimed') &&
      <Button secondary label="Review Maps handoff"
        onPress={() => router.navigate({ pathname: '/recommendation', params: { id: trip.id } })} />}
    {!active && status === 'EXPIRED' && <Text style={styles.body}>The last recommendation expired.</Text>}
    {!active && <>
      <TextInput ref={destinationInput} style={styles.input} accessibilityLabel="Where are you going?" placeholder="Where are you going?"
        placeholderTextColor="#666760" value={query} editable={!busy} autoCorrect={false}
        returnKeyType="search" submitBehavior="blurAndSubmit" onChangeText={(value) => {
          setQuery(value);
          setSelected(false);
          setMapsUnavailable(false);
          setMessage('');
        }}
        onSubmitEditing={() => { if (match) selectDestination(); }} />
      {!selected && (match ? <Pressable accessibilityRole="button" style={styles.card} onPress={selectDestination}>
        <Text style={styles.strong}>{destinationLabel}</Text>
        <Text style={styles.body}>Manhattan</Text>
      </Pressable> : <Text style={styles.body}>Times Square is available in this demo.</Text>)}
      {selected && <View style={styles.card}>
        <Text style={styles.label}>YOUR ROUTE · FROM ASTORIA BLVD</Text>
        <View style={styles.brandRow}>
          <Bullet line="N" size={34} />
          <View style={styles.legText}>
            <Text style={styles.strong}>Toward Manhattan</Text>
            <Text style={styles.body}>Direct · About 27 min</Text>
          </View>
        </View>
      </View>}
      <Button label="Continue in Google Maps  ↗" disabled={busy || !selected || !loaded || failed}
        onPress={() => void start('app')} />
      {mapsUnavailable && <>
        <Button secondary label="Open Google Maps in browser" disabled={busy} onPress={() => void start('browser')} />
        <Button secondary label="Run demo here" disabled={busy} onPress={() => void start('here')} />
      </>}
    </>}
    {!!message && <Text accessibilityRole="alert" style={styles.body}>{message}</Text>}
    {lateAlarm && active && <>
      <Text style={styles.body}>Android may deliver this alert late. Allow Alarms & reminders for StayOrSwitch, then start the demo again.</Text>
      <Button secondary label="Allow Alarms & reminders" onPress={() => void openDemoAlarmSettings().catch(() => {})} />
    </>}
    <Text style={[styles.body, { fontSize: 12, lineHeight: 16, textAlign: 'center' }]}>
      Quiet in the background. You stay in control.
    </Text>
    {internalTools && <Button secondary label="Developer tools" onPress={() => router.push('/demo')} />}
    {showLive && <Button secondary label="Return to live search" onPress={showLive} />}
  </Page>;
}
