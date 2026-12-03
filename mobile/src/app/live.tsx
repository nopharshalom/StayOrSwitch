import { Stack } from 'expo-router';
import * as Notifications from 'expo-notifications';
import * as SecureStore from 'expo-secure-store';
import { useEffect, useRef, useState } from 'react';
import { AppState, Linking, Platform, Text, TextInput, View } from 'react-native';
import { api, liveConfigured, liveDecision } from '../api';
import type { Candidate, CandidateSet, Trip } from '../api';
import type { Instruction } from '../domain';
import { Button, DecisionCard, Instructions, Page, styles } from '../ui';

const credentialKey = 'pilot-credential';
const tripKey = 'active-pilot-trip';
const stopKey = 'pending-pilot-stop';
const commuteKey = 'saved-pilot-commute';

export default function Live() {
  const [credential, setCredential] = useState('');
  const [origin, setOrigin] = useState('');
  const [destination, setDestination] = useState('');
  const [candidates, setCandidates] = useState<CandidateSet | null>(null);
  const [trip, setTrip] = useState<Trip | null>(null);
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [accepted, setAccepted] = useState<Instruction[]>([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [online, setOnline] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [pendingStop, setPendingStop] = useState<string | null>(null);
  const [restored, setRestored] = useState(false);
  const [previousTripId, setPreviousTripId] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const handledNotification = useRef<string | null>(null);
  const active = useRef<{ token: string; tripId: string | null }>({ token: '', tripId: null });

  useEffect(() => {
    if (!liveConfigured) return;
    let alive = true;
    async function restore() {
      const [token, id, pending, commute] = await Promise.all([
        SecureStore.getItemAsync(credentialKey), SecureStore.getItemAsync(tripKey), SecureStore.getItemAsync(stopKey), SecureStore.getItemAsync(commuteKey),
      ]);
      if (!alive || !token) return;
      setCredential(token);
      if (commute) {
        const saved = JSON.parse(commute) as { origin: string; destination: string };
        setOrigin(saved.origin);
        setDestination(saved.destination);
      }
      active.current = { token, tripId: id };
      setPreviousTripId(id);
      if (pending) {
        setPendingStop(pending);
        await api(token, `/v2/trips/${pending}`, 'DELETE');
        await Promise.all([SecureStore.deleteItemAsync(stopKey), SecureStore.deleteItemAsync(tripKey)]);
        if (alive) { setPendingStop(null); setPreviousTripId(null); }
      } else if (id) {
        const existing = await api<Trip>(token, `/v2/trips/${id}`);
        if (alive) { setTrip(existing); setOnline(true); }
      }
    }
    restore().catch(() => { if (alive) setMessage('Could not check your trip. Reconnect and refresh.'); })
      .finally(() => { if (alive) setRestored(true); });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!liveConfigured || !restored) return;
    async function handle(response: Notifications.NotificationResponse) {
      const key = response.notification.request.identifier;
      const payload = response.notification.request.content.data;
      const { token, tripId } = active.current;
      if (handledNotification.current === key || !token || !tripId || !payload || payload.trip_id !== tripId) return;
      handledNotification.current = key;
      Notifications.clearLastNotificationResponse();
      const current = await api<Trip>(token, `/v2/trips/${tripId}`);
      if (current.evaluation?.recommendation_id !== payload.recommendation_id ||
          current.route_version !== payload.route_version ||
          Date.parse(current.evaluation?.expires_at ?? '') <= Date.now()) {
        setTrip(current);
        setMessage('The alert has expired. Here is the latest trip status.');
        return;
      }
      if (response.actionIdentifier === 'STAY') {
        setTrip(await api<Trip>(token, `/v2/trips/${tripId}/recommendations/${payload.recommendation_id}/actions`,
          'POST', { action: 'STAY', route_version: current.route_version, idempotency_key: `${payload.recommendation_id}-stay` }));
      } else {
        setTrip(current);
        setHidden(false);
      }
      setOnline(true);
    }
    const receive = (item: Notifications.NotificationResponse) => {
      handle(item).catch(() => { setOnline(false); setMessage('Reconnect to review this alert.'); });
    };
    const previous = Notifications.getLastNotificationResponse();
    if (previous) receive(previous);
    const subscription = Notifications.addNotificationResponseReceivedListener(receive);
    return () => subscription.remove();
  }, [restored]);

  useEffect(() => {
    if (!trip?.trip_id || pendingStop) return;
    const id = trip.trip_id;
    let alive = true;
    async function refresh() {
      if (AppState.currentState !== 'active') return;
      try {
        const current = await api<Trip>(active.current.token, `/v2/trips/${id}`);
        if (alive && active.current.tripId === id) {
          setTrip((previous) => previous && previous.route_version > current.route_version ? previous : current);
          setOnline(true);
          setExpired(Date.parse(current.evaluation?.expires_at ?? "") <= Date.now());
        }
      } catch {
        if (alive) setOnline(false);
      }
    }
    const timer = setInterval(refresh, 10000);
    const appState = AppState.addEventListener('change', refresh);
    return () => { alive = false; clearInterval(timer); appState.remove(); };
  }, [trip?.trip_id, pendingStop]);

  useEffect(() => {
    if (!trip?.evaluation?.expires_at) return;
    const delay = Date.parse(trip.evaluation.expires_at) - Date.now();
    const timer = setTimeout(() => setExpired(true), Math.max(0, delay));
    return () => { clearTimeout(timer); };
  }, [trip?.evaluation?.expires_at]);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setMessage('');
    try { await work(); }
    catch (err) { setMessage(err instanceof Error ? err.message : 'Request failed.'); }
    finally { setBusy(false); }
  }

  async function findRoutes() {
    setCandidates(null);
    setSelected(null);
    const result = await api<CandidateSet>(credential, '/v2/candidates', 'POST', { origin, destination });
    await SecureStore.setItemAsync(credentialKey, credential);
    await SecureStore.setItemAsync(commuteKey, JSON.stringify({ origin, destination }));
    active.current.token = credential;
    setCandidates(result);
    if (!result.routes.length) setMessage('No supported candidates were returned for this trip.');
  }

  async function start() {
    if (!selected || !candidates?.candidate_set_id) return;
    const next = await api<Trip>(credential, '/v2/trips', 'POST', {
      candidate_set_id: candidates.candidate_set_id, selected_route_id: selected.id, state: 'AT_ORIGIN', monitor_minutes: 20,
    });
    active.current = { token: credential, tripId: next.trip_id };
    await SecureStore.setItemAsync(tripKey, next.trip_id);
    setTrip(next);
    setExpired(Date.parse(next.evaluation?.expires_at ?? "") <= Date.now());
    setOnline(true);
    setHidden(false);
    if (Platform.OS !== 'ios' || next.shadow) return;
    try {
      await Notifications.setNotificationCategoryAsync('TRIP_DECISION', [
        { identifier: 'REVIEW', buttonTitle: 'Review switch', options: { opensAppToForeground: true } },
        { identifier: 'STAY', buttonTitle: 'Keep route', options: { opensAppToForeground: true } },
      ]);
      const permission = await Notifications.requestPermissionsAsync();
      if (permission.granted) {
        const device = await Notifications.getDevicePushTokenAsync();
        await api(credential, '/v2/device', 'PUT', { token: device.data });
      } else {
        setMessage('Notifications are off. You can review updates here.');
      }
    } catch {
      setMessage('Push registration was unavailable. You can review updates here.');
    }
  }

  async function checkIn(state: string) {
    if (!trip) return;
    const next = await api<Trip>(credential, `/v2/trips/${trip.trip_id}/check-ins`, 'POST',
      { state, platform_stop_id: state === 'WAITING' ? trip.waiting_platform : null });
    setTrip(next);
    setExpired(Date.parse(next.evaluation?.expires_at ?? "") <= Date.now());
    setOnline(true);
    setHidden(false);
  }

  async function apply(action: 'STAY' | 'SWITCH' | 'DISMISS') {
    const rec = trip?.evaluation?.recommendation_id;
    if (!trip || !rec || !online || expired) return;
    const instructions = trip.evaluation?.instructions ?? [];
    const next = await api<Trip>(credential, `/v2/trips/${trip.trip_id}/recommendations/${rec}/actions`, 'POST',
      { action, route_version: trip.route_version, idempotency_key: `${rec}-${action.toLowerCase()}` });
    if (action === 'SWITCH') setAccepted(instructions);
    setTrip(next);
    setExpired(Date.parse(next.evaluation?.expires_at ?? "") <= Date.now());
    setHidden(true);
  }

  async function stop() {
    const id = pendingStop ?? trip?.trip_id ?? active.current.tripId;
    if (!id) return;
    setPendingStop(id);
    setTrip(null);
    setAccepted([]);
    active.current.tripId = null;
    await SecureStore.setItemAsync(stopKey, id);
    await api(credential, `/v2/trips/${id}`, 'DELETE');
    await Promise.all([SecureStore.deleteItemAsync(stopKey), SecureStore.deleteItemAsync(tripKey)]);
    setPendingStop(null);
    setPreviousTripId(null);
  }

  async function maps() {
    if (!destination.trim()) throw new Error('Enter the destination to open directions.');
    const startAt = accepted[0]?.station || origin;
    const link = 'https://www.google.com/maps/dir/?api=1&travelmode=transit'
      + `&origin=${encodeURIComponent(startAt)}&destination=${encodeURIComponent(destination)}`;
    try { await Linking.openURL(link); }
    catch { throw new Error('Could not open Maps. Use the station and direction shown here.'); }
  }

  const decision = trip && online && !hidden && !trip.shadow ? liveDecision(trip) : null;
  const canAct = !!trip?.evaluation?.recommendation_id && !expired;
  return <Page>
    <Stack.Screen options={{ title: 'Live pilot' }} />
    <Text style={styles.brand}>Stay/Switch · Live pilot</Text>
    {!liveConfigured && <Text style={styles.body}>A pilot service has not been configured for this build.</Text>}
    {!!message && <Text accessibilityRole="alert" style={styles.body}>{message}</Text>}
    {pendingStop && <Button label="Retry stopping monitoring" disabled={busy} onPress={() => run(stop)} />}
    {liveConfigured && restored && !trip && !pendingStop && <>
      <Text accessibilityRole="header" style={styles.title}>Plan a trip</Text>
      <TextInput style={styles.input} accessibilityLabel="Pilot credential" placeholder="Pilot credential"
        secureTextEntry autoCapitalize="none" value={credential} onChangeText={setCredential} />
      <TextInput style={styles.input} accessibilityLabel="Origin" placeholder="Origin" value={origin} onChangeText={setOrigin} />
      <TextInput style={styles.input} accessibilityLabel="Destination" placeholder="Destination" value={destination} onChangeText={setDestination} />
      <Button secondary label="Clear saved commute" disabled={busy || (!origin && !destination)}
        onPress={() => run(async () => {
          await SecureStore.deleteItemAsync(commuteKey);
          setOrigin(''); setDestination(''); setCandidates(null); setSelected(null);
        })} />
      <Button label="Find routes" disabled={busy || !credential || !origin || !destination} onPress={() => run(findRoutes)} />
      {candidates?.routes.map((item) => <View style={styles.card} key={item.id}>
        <Instructions legs={item.instructions} />
        <Button secondary label={selected?.id === item.id ? 'My route selected' : 'Choose as my route'}
          onPress={() => setSelected(item)} disabled={busy} />
      </View>)}
      {selected && <Button label="Start monitoring · leaving now" disabled={busy} onPress={() => run(start)} />}
      {!!previousTripId && <Button secondary label="Stop previous trip" disabled={busy} onPress={() => run(stop)} />}
    </>}
    {trip && <>
      <Text accessibilityRole="header" style={styles.title}>Your active trip</Text>
      <Text style={styles.body}>{online ? trip.state.toLowerCase().replaceAll('_', ' ') : 'Connection unavailable'}</Text>
      {selected && !accepted.length && <Instructions legs={selected.instructions} />}
      {expired && decision?.action === 'SWITCH' && <Text style={styles.body}>This decision has expired.</Text>}
      {trip.evaluation && online && <Text style={styles.body}>Last assessed {new Date(trip.evaluation.cutoff).toLocaleTimeString()}</Text>}
      {trip.shadow ? <Text style={styles.body}>Shadow mode · this trip is being evaluated for testing.</Text> :
        decision ? <DecisionCard decision={decision} /> :
        <Text style={styles.body}>No actionable comparison is available. Confirm your status for another update.</Text>}
      {decision?.action === 'SWITCH' && canAct && <>
        <Button label="Select alternative" disabled={busy} onPress={() => run(() => apply('SWITCH'))} />
        <Button secondary label="Keep my route" disabled={busy} onPress={() => run(() => apply('STAY'))} />
        <Button secondary label="Dismiss" disabled={busy} onPress={() => run(() => apply('DISMISS'))} />
      </>}
      {!!accepted.length && <View style={styles.card}><Text style={styles.heading}>Alternative selected</Text>
        <Instructions legs={accepted} /></View>}
      {online && !['STOPPED', 'EXPIRED', 'COMPLETED'].includes(trip.state) && <>
        {trip.waiting_platform && <Button secondary label={`I’m waiting on platform ${trip.waiting_platform}`}
          disabled={busy} onPress={() => run(() => checkIn('WAITING'))} />}
        {trip.state === 'UNKNOWN' && <Button secondary label="I’m at the starting point"
          disabled={busy} onPress={() => run(() => checkIn('AT_ORIGIN'))} />}
        <Button secondary label="I’m walking" disabled={busy} onPress={() => run(() => checkIn('WALKING'))} />
        <Button secondary label="I’ve boarded" disabled={busy} onPress={() => run(() => checkIn('ON_TRAIN'))} />
        {trip.state === 'ON_TRAIN' && <Text style={styles.body}>Live comparisons resume only for supported pre-boarding trips.</Text>}
      </>}
      <Button secondary label="Continue in Google Maps" onPress={() => run(maps)} disabled={busy} />
      <Button secondary label="Stop monitoring" onPress={() => run(stop)} disabled={busy} />
    </>}
  </Page>;
}
