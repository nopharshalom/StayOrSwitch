import { randomUUID } from 'expo-crypto';
import * as Location from 'expo-location';
import { router, Stack } from 'expo-router';
import * as SecureStore from 'expo-secure-store';
import { useEffect, useRef, useState } from 'react';
import { AppState, Image, Linking, Pressable, Text, TextInput, View } from 'react-native';
import { api, apiBaseUrl, ApiError, type Candidate, type CandidateSet, type ConfirmationPrompt, type ObservationAck, type Trip } from './api';
import type { components } from './contract.generated';
import { openDirections } from './demo-trip';
import { internalTools } from './internal';
import {
  getNativeTripLocationStatus, markServerStopConfirmed, reconcileNativeTripState,
  requestTripLocationPermission, startNativeTripLocation, stopNativeTripLocation,
  watchNativeLocationStatus, type TripLocationStatus,
} from './trip-location';
import { Button, Page, styles } from './ui';

type Place = components['schemas']['Place'];
type Match = components['schemas']['PlaceMatch'];
type Endpoint = Pick<Place, 'label' | 'latitude' | 'longitude'> & { place_id?: string };
type Preference = { placeId: string; pattern: string };

const recentKey = 'live-journey-recent';
const activeTripKey = 'active-pilot-trip';
const preferenceKey = 'live-journey-preference';

function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : 'Could not connect. Check your connection and try again.';
}

function PlaceSearch({ credential, label, onEdit, onSelect, disabled }: {
  credential: string; label: string; disabled?: boolean; onEdit: () => void; onSelect: (place: Place) => void;
}) {
  const [input, setInput] = useState('');
  const [matches, setMatches] = useState<Match[]>([]);
  const [state, setState] = useState('');
  const [session, setSession] = useState(randomUUID);
  const [resolved, setResolved] = useState(false);
  const generation = useRef(0);
  const resolve = useRef<AbortController | null>(null);

  useEffect(() => () => resolve.current?.abort(), []);
  useEffect(() => {
    const controller = new AbortController();
    if (resolved || input.trim().length < 2) return;
    const timer = setTimeout(() => {
      setState('Searching…');
      api<{ suggestions: Match[] }>(credential, '/v2/places/autocomplete', 'POST',
        { query: input.trim(), session }, controller.signal).then(({ suggestions }) => {
        if (controller.signal.aborted) return;
        setMatches(suggestions);
        setState(suggestions.length ? '' : 'No places found.');
      }).catch(error => { if (!controller.signal.aborted) setState(errorText(error)); });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [credential, input, resolved, session]);

  async function choose(match: Match) {
    if (resolve.current || disabled) return;
    const serial = ++generation.current;
    const controller = new AbortController();
    resolve.current = controller;
    setResolved(true);
    setMatches([]);
    setInput(match.name);
    setState('Resolving place…');
    try {
      const place = await api<Place>(credential, '/v2/places/resolve', 'POST',
        { place_id: match.place_id, session }, controller.signal);
      if (serial !== generation.current || controller.signal.aborted) return;
      onSelect({ ...place, label: match.name });
      setState('');
    } catch (error) {
      if (!controller.signal.aborted) setState(errorText(error));
    } finally {
      if (resolve.current === controller) resolve.current = null;
    }
  }

  return <View style={{ gap: 8 }}>
    <TextInput style={styles.input} value={input} editable={!disabled} placeholder={label} accessibilityLabel={label}
      autoCorrect={false} clearButtonMode="while-editing" onChangeText={value => {
        resolve.current?.abort();
        resolve.current = null;
        generation.current += 1;
        if (resolved || !value.trim()) setSession(randomUUID());
        setInput(value);
        setMatches([]);
        setState('');
        setResolved(false);
        onEdit();
      }} />
    {matches.map(match => <Pressable key={match.place_id} accessibilityRole="button" style={styles.card}
      onPress={() => void choose(match)}>
      <Text style={styles.strong}>{match.name}</Text>
      {!!match.secondary && <Text style={styles.body}>{match.secondary}</Text>}
    </Pressable>)}
    {matches.length > 0 && <GoogleCredit />}
    {!!state && <Text accessibilityLiveRegion="polite" style={styles.body}>{state}</Text>}
  </View>;
}

function GoogleCredit() {
  return <Text accessibilityLabel="Source Google Maps" style={styles.strong}>Google Maps</Text>;
}

function mapsEndpoint(point: Endpoint) {
  return `${point.latitude},${point.longitude}`;
}

function webDirections(origin: Endpoint, destination: Place) {
  return `https://www.google.com/maps/dir/?api=1&origin=${encodeURIComponent(mapsEndpoint(origin))}`
    + `&destination=${encodeURIComponent(mapsEndpoint(destination))}&destination_place_id=${encodeURIComponent(destination.place_id)}`
    + `&travelmode=transit${origin.place_id ? '&origin_place_id=' + encodeURIComponent(origin.place_id) : ''}`;
}

export function LiveJourney({ credential, tokenReady, onDemo, onCredential }: {
  credential: string; tokenReady: boolean; onDemo: () => void; onCredential: (token: string) => void;
}) {
  const [pilotToken, setPilotToken] = useState('');
  const [origin, setOrigin] = useState<Endpoint | null>(null);
  const [destination, setDestination] = useState<Place | null>(null);
  const [manual, setManual] = useState(false);
  const [finding, setFinding] = useState(false);
  const [candidates, setCandidates] = useState<CandidateSet | null>(null);
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [alternatives, setAlternatives] = useState(false);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [mapsFailed, setMapsFailed] = useState(false);
  const [assessment, setAssessment] = useState<Trip | null>(null);
  const [tripId, setTripId] = useState<string | null>(null);
  const [activeTripId, setActiveTripId] = useState<string | null>(null);
  const [monitoring, setMonitoring] = useState<Trip | null>(null);
  const [monitorUnavailable, setMonitorUnavailable] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [reload, setReload] = useState(0);
  const [recent, setRecent] = useState<string[]>([]);
  const [saved, setSaved] = useState<Preference | null>(null);
  const [consentedRoute, setConsentedRoute] = useState<string | null>(null);
  const consentKey = candidates?.candidate_set_id && selected
    ? candidates.candidate_set_id + ':' + selected.id : null;
  const monitoringConsent = consentKey !== null && consentedRoute === consentKey;
  const [pilotConnection, setPilotConnection] = useState<'ready' | 'offline' | null>(null);
  const [nativeStatus, setNativeStatus] = useState<TripLocationStatus | null>(null);
  const guard = useRef(false);
  const locationGeneration = useRef(0);
  const observedAt = useRef(0);
  const refreshReference = useRef<string | null>(null);
  const receipt = useRef<{ fingerprint: string; key: string } | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([SecureStore.getItemAsync(recentKey), SecureStore.getItemAsync(preferenceKey)])
      .then(([ids, preference]) => {
        if (!active) return;
        if (ids) setRecent(JSON.parse(ids) as string[]);
        if (preference) setSaved(JSON.parse(preference) as Preference);
      }).catch(() => {});
    void getNativeTripLocationStatus().then(status => {
      if (active && status) setNativeStatus(status);
    }).catch(() => {});
    const sub = watchNativeLocationStatus(status => {
      if (active) setNativeStatus(status);
    });
    return () => { active = false; sub.remove(); locationGeneration.current += 1; };
  }, []);

  useEffect(() => {
    if (!credential) return;
    let active = true;
    SecureStore.getItemAsync(activeTripKey).then(id => {
      if (active && id) setActiveTripId(current => current ?? id);
    }).catch(() => {});
    return () => { active = false; };
  }, [credential]);

  useEffect(() => {
    if (!credential || !activeTripId) return;
    const id = activeTripId;
    let request: AbortController | undefined;
    function refresh() {
      if (AppState.currentState !== 'active' || request) return;
      const controller = new AbortController();
      request = controller;
      const timeout = setTimeout(() => controller.abort(), 5000);
      api<Trip>(credential, `/v2/trips/${id}`, 'GET', undefined, controller.signal).then(result => {
        if (controller.signal.aborted) return;
        setMonitoring(result);
        setMonitorUnavailable(false);
        void reconcileNativeTripState(result).then(status => { if (status) setNativeStatus(status); }).catch(() => {});
      }).catch(error => {
        if (request !== controller) return;
        if (error instanceof ApiError && ([401, 404, 410].includes(error.status))) {
          setActiveTripId(null);
          setMonitoring(null);
          if (error.status === 401) {
            onCredential('');
            void SecureStore.deleteItemAsync('pilot-credential').catch(() => {});
          }
          void stopNativeTripLocation(id, true).catch(() => {});
          void SecureStore.deleteItemAsync(activeTripKey).catch(() => {});
        } else setMonitorUnavailable(true);
      }).finally(() => {
        clearTimeout(timeout);
        if (request === controller) request = undefined;
      });
    }
    refresh();
    const timer = setInterval(refresh, 10000);
    const subscription = AppState.addEventListener('change', refresh);
    return () => {
      clearInterval(timer);
      subscription.remove();
      const pending = request;
      request = undefined;
      pending?.abort();
    };
  }, [credential, activeTripId, onCredential]);

  useEffect(() => {
    if (!credential) return;
    let pending: AbortController | undefined;
    function verifyAccess() {
      if (AppState.currentState !== 'active' || pending) return;
      const controller = new AbortController();
      pending = controller;
      const timeout = setTimeout(() => controller.abort(), 5000);
      api(credential, '/v2/session', 'GET', undefined, controller.signal).then(() => {
        if (!controller.signal.aborted) setPilotConnection('ready');
      }).catch(error => {
        if (pending !== controller) return;
        if (error instanceof ApiError && error.status === 401) {
          if (activeTripId) void stopNativeTripLocation(activeTripId, true).catch(() => {});
          void SecureStore.deleteItemAsync('pilot-credential').catch(() => {});
          onCredential('');
        } else setPilotConnection('offline');
      }).finally(() => {
        clearTimeout(timeout);
        if (pending === controller) pending = undefined;
      });
    }
    verifyAccess();
    const subscription = AppState.addEventListener('change', verifyAccess);
    return () => {
      subscription.remove();
      const controller = pending;
      pending = undefined;
      controller?.abort();
    };
  }, [credential, onCredential, activeTripId]);

  async function stopMonitoring() {
    if (!activeTripId || guard.current) return;
    guard.current = true;
    const id = activeTripId;
    setStopping(true);
    // Stop local collection and clear buffered coordinates immediately even if offline.
    const stoppedStatus = await stopNativeTripLocation(id, false).catch(() => null);
    if (stoppedStatus) setNativeStatus(stoppedStatus);
    setActiveTripId(null);
    setTripId(current => current === id ? null : current);
    if (receipt.current) receipt.current = null;
    await SecureStore.deleteItemAsync(activeTripKey).catch(() => {});
    try {
      const result = await api<Trip>(credential, `/v2/trips/${id}`, 'DELETE');
      await markServerStopConfirmed(id).catch(() => {});
      setMonitoring(result);
      setMonitorUnavailable(false);
    } catch {
      setMonitoring(prev => prev ? { ...prev, lifecycle: 'STOPPED', state: 'STOPPED' } : null);
      setMessage('Monitoring stopped on this phone. Server stop will sync when reconnected.');
    } finally {
      guard.current = false;
      setStopping(false);
    }
  }

  async function answerConfirmation(prompt: ConfirmationPrompt, confirmed: boolean) {
    if (!activeTripId || !monitoring || guard.current) return;
    guard.current = true;
    setBusy(true);
    setMessage('');
    try {
      await api<ObservationAck>(credential, `/v2/trips/${activeTripId}/observations`, 'POST', {
        observations: [{
          event_id: randomUUID(),
          route_version: monitoring.route_version,
          observed_at: Date.now() / 1000,
          recorded_at: Date.now() / 1000,
          source: 'RIDER_CONFIRMATION',
          ...(confirmed
            ? { reported_line: prompt.line, reported_direction: prompt.direction ?? undefined }
            : { confirmation_declined: true }),
        }],
      });
      const updated = await api<Trip>(credential, `/v2/trips/${activeTripId}`);
      setMonitoring(updated);
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      guard.current = false;
      setBusy(false);
    }
  }

  async function connect() {
    if (guard.current) return;
    guard.current = true;
    setBusy(true);
    setMessage('');
    try {
      const token = pilotToken.trim();
      await api(token, '/v2/session');
      await SecureStore.setItemAsync('pilot-credential', token);
      onCredential(token);
      setPilotToken('');
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      guard.current = false;
      setBusy(false);
    }
  }

  async function locate() {
    const serial = ++locationGeneration.current;
    setManual(false);
    setOrigin(null);
    setFinding(true);
    try {
      const permission = await Location.requestForegroundPermissionsAsync();
      if (!permission.granted || permission.ios?.accuracy === "reduced"
        || !await Location.hasServicesEnabledAsync()) throw Error();
      const options = { maxAge: 60_000, requiredAccuracy: 100 };
      const location = await Location.getLastKnownPositionAsync(options) ?? await new Promise<Location.LocationObject>(
        (accept, reject) => {
          const timer = setTimeout(() => reject(Error()), 8000);
          Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.High })
            .then(accept, reject).finally(() => clearTimeout(timer));
        });
      const { latitude, longitude, accuracy } = location.coords;
      if (accuracy === null || accuracy > 100 || Date.now() - location.timestamp > 60_000) throw Error();
      if (locationGeneration.current === serial) {
        observedAt.current = location.timestamp;
        setOrigin({ label: 'Current location', latitude, longitude });
      }
    } catch {
      if (locationGeneration.current === serial) setManual(true);
    } finally {
      if (locationGeneration.current === serial) setFinding(false);
    }
  }

  function destinationPicked(place: Place) {
    setDestination(place);
    if (!manual && !finding) void locate();
  }

  useEffect(() => {
    const controller = new AbortController();
    Promise.resolve().then(() => {
      if (controller.signal.aborted) return;
      setCandidates(null);
      setSelected(null);
      setTripId(null);
      setAssessment(null);
      setMapsFailed(false);
      setAlternatives(false);
      setLoading(Boolean(credential && origin && destination));
    });
    if (!credential || !origin || !destination) return () => controller.abort();
    const { label, latitude, longitude, place_id } = destination;
    api<CandidateSet>(credential, '/v2/candidates', 'POST',
      { origin, destination: { label, latitude, longitude, place_id } }, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      const ordered = [...result.routes].sort((a, b) =>
        (a.planned_seconds ?? Infinity) - (b.planned_seconds ?? Infinity) || a.id.localeCompare(b.id));
      setCandidates({ ...result, routes: ordered });
      const supported = ordered.filter(route => route.supported !== false);
      const held = refreshReference.current;
      refreshReference.current = null;
      const refreshed = held ? supported.find(route => route.id === held) : undefined;
      const preferred = supported.filter(route => saved?.placeId === place_id && saved.pattern === route.pattern_id);
      setSelected(refreshed ?? (preferred.length === 1 ? preferred[0] : supported[0]) ?? null);
      if (held && !refreshed) setMessage('Your selected route is unavailable. Review the new options.');
    }).catch(error => { if (!controller.signal.aborted) setMessage(errorText(error)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  // A saved preference is applied on the next search, without refetching the current set.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [credential, origin, destination, reload]);

  function refreshCandidates() {
    refreshReference.current = selected?.id ?? null;
    setMessage('Routes expired. Review the refreshed route before continuing.');
    setReload(n => n + 1);
  }

  async function continueInMaps(browser = false, skipMonitoring = false) {
    if (guard.current || !origin || !destination) return;
    guard.current = true;
    setBusy(true);
    setMessage('');
    try {
      const registerTrip = !tripId && selected && candidates?.candidate_set_id && (manual || (!skipMonitoring && monitoringConsent));
      if (registerTrip && selected && candidates?.candidate_set_id) {
        const fingerprint = candidates.candidate_set_id + ':' + selected.id;
        const departure = Date.parse(selected.first_departure_at ?? '');
        if (!manual && receipt.current?.fingerprint !== fingerprint && Date.now() - observedAt.current > 60_000) {
          setMessage('Refresh your current location and review the new route.');
          await locate();
          return;
        }
        if (receipt.current?.fingerprint !== fingerprint
          && (Date.parse(candidates.expires_at ?? '') <= Date.now() || departure <= Date.now())) {
          refreshCandidates();
          return;
        }
        if (!manual) {
          const permitted = await requestTripLocationPermission();
          if (!permitted) {
            setMessage('Location permission is off. Enable When In Use access to monitor, or open Maps without monitoring.');
            return;
          }
        }
        if (receipt.current?.fingerprint !== fingerprint) receipt.current = { fingerprint, key: randomUUID() };
        const trip = await api<Trip>(credential, '/v2/trips', 'POST', {
          candidate_set_id: candidates.candidate_set_id, selected_route_id: selected.id,
          preview: manual, idempotency_key: receipt.current.key,
          continuous: !manual, monitoring_consent: !manual ? monitoringConsent : false,
          observed_at: manual ? undefined : observedAt.current / 1000,
        });
        if (trip.reference_id !== selected.id) throw Error('The route changed. Search again.');
        setTripId(trip.trip_id);
        if (!manual) {
          setActiveTripId(trip.trip_id);
          setMonitoring(trip);
          setMonitorUnavailable(false);
          await SecureStore.setItemAsync(activeTripKey, trip.trip_id).catch(() => {});
          if (apiBaseUrl) {
            const locStatus = await startNativeTripLocation({
              tripId: trip.trip_id,
              routeVersion: trip.route_version,
              apiBaseUrl,
              token: credential,
              expiresAtIso: trip.expires_at,
            }).catch(() => null);
            if (locStatus?.collecting) setNativeStatus(locStatus);
            else {
              await api<Trip>(credential, `/v2/trips/${trip.trip_id}`, 'DELETE').catch(() => {});
              await SecureStore.deleteItemAsync(activeTripKey).catch(() => {});
              setActiveTripId(null);
              setTripId(null);
              setMonitoring(null);
              receipt.current = null;
              setMessage('Location monitoring could not start. You can open Maps without monitoring.');
              return;
            }
          }
        }
      }
      try {
        if (browser) await Linking.openURL(webDirections(origin, destination));
        else await openDirections(mapsEndpoint(origin), mapsEndpoint(destination));
        setMapsFailed(false);
        const ids = [destination.place_id];
        setRecent(ids);
        void SecureStore.setItemAsync(recentKey, JSON.stringify(ids)).catch(() => {});
      } catch {
        setMapsFailed(true);
        setMessage('Google Maps could not open. Retry or open directions in your browser.');
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 410) refreshCandidates();
      else setMessage(errorText(error));
    } finally {
      guard.current = false;
      setBusy(false);
    }
  }

  async function inspectAssessment() {
    const id = tripId ?? activeTripId;
    if (!id) return;
    try {
      setAssessment(await api<Trip>(credential, `/v2/trips/${id}`));
    } catch (error) { setMessage(errorText(error)); }
  }

  async function reopen(placeId: string) {
    setMessage('');
    try {
      destinationPicked(await api<Place>(credential, '/v2/places/resolve', 'POST', { place_id: placeId }));
    } catch (error) { setMessage(errorText(error)); }
  }

  return <Page adjustForKeyboard>
    <Stack.Screen options={{ headerShown: false }} />
    <View style={styles.brandRow}>
      <Image accessible={false} source={require('../assets/branding/app-icon.png')}
        style={{ width: 40, height: 40, borderRadius: 12 }} />
      <Text style={styles.brand}>StayOrSwitch</Text>
    </View>
    <Text accessibilityRole="header" style={[styles.title, styles.homeTitle]}>
      Stay in <Text style={styles.accent}>Google Maps.</Text>{'\n'}We’ll tell you when to switch.
    </Text>
    <Text style={styles.body}>Plan an NYC subway trip. Live alerts are off during testing.</Text>
    {!tokenReady ? <Text style={styles.status}>Checking pilot access…</Text> : !credential
      ? <>
        <TextInput style={styles.input} placeholder="Pilot access code" accessibilityLabel="Pilot access code"
          secureTextEntry autoCapitalize="none" autoCorrect={false} value={pilotToken}
          onChangeText={setPilotToken} editable={!busy} />
        <Button label="Connect" disabled={busy || !pilotToken.trim()} onPress={() => void connect()} />
      </>
      : <>
      {pilotConnection && <Text accessibilityLiveRegion="polite" style={styles.status}>
        {pilotConnection === 'ready' ? 'Pilot connected' : 'Pilot connection unavailable'}
      </Text>}
      <PlaceSearch credential={credential} label="Where are you going?" disabled={busy}
        onEdit={() => { refreshReference.current = null; setDestination(null); setMessage(''); }} onSelect={destinationPicked} />
      {destination && <>
        <Text style={styles.strong}>{destination.label}</Text>
        <GoogleCredit />
        {destination.attributions.map(item => <Text key={item.name} style={styles.body}
          onPress={item.uri && /^https?:\/\//.test(item.uri) ? () => void Linking.openURL(item.uri!) : undefined}>
          {item.name}
        </Text>)}
        {finding && <Text style={styles.body}>Finding your current location…</Text>}
        {!manual && <Button secondary label="Change origin" disabled={busy} onPress={() => {
          locationGeneration.current += 1;
          setFinding(false);
          setOrigin(null);
          setManual(true);
        }} />}
        {manual && <>
          <PlaceSearch credential={credential} label="Search for a starting point" disabled={busy}
            onEdit={() => setOrigin(null)} onSelect={place => {
              const { latitude, longitude, place_id, label } = place;
              setOrigin({ latitude, longitude, place_id, label });
            }} />
          <Button secondary label="Use current location" disabled={busy} onPress={() => void locate()} />
        </>}
      </>}
      {!!origin && <Text style={styles.body}>{manual ? 'Preview from ' : 'From '}{origin.label}</Text>}
      {!!origin && loading && <Text style={styles.status}>Finding subway routes…</Text>}
      {selected && <View style={styles.card}>
        {selected.instructions.map((leg, index) => <Text key={index} style={styles.strong}>
          {leg.line} train{leg.direction ? ` · Toward ${leg.direction}` : ''}{'\n'}{leg.station} → {leg.exit}
        </Text>)}
        {selected.planned_seconds != null && <Text style={styles.body}>
          Google planned · About {Math.ceil(selected.planned_seconds / 60)} min
        </Text>}
        <GoogleCredit />
        {!selected.access_verified && <Text style={styles.body}>Platform access has not been verified.</Text>}
      </View>}
      {(candidates?.routes.filter(route => route.supported !== false).length ?? 0) > 1 && !tripId &&
        <Button secondary label="Other routes" disabled={busy} onPress={() => setAlternatives(!alternatives)} />}
      {alternatives && !tripId && candidates?.routes.filter(route => route.supported !== false).map(route =>
        <Button key={route.id} secondary disabled={busy} label={route.instructions.map(leg =>
          `${leg.line} · ${leg.station}`).join(' → ') + (route.planned_seconds != null
          ? ` · ${Math.ceil(route.planned_seconds / 60)} min` : '')}
          onPress={() => { setSelected(route); setAlternatives(false); }} />)}
      {candidates && !selected && <Text style={styles.body}>StayOrSwitch cannot evaluate these directions.</Text>}
      {origin && destination && !manual && selected && !tripId && <View style={styles.card}>
        <Text style={styles.strong}>Trip-scoped location monitoring</Text>
        <Text style={styles.body}>
          Uses When In Use location while Google Maps is open to infer subway progress for this trip only. Stops automatically when you stop or the trip ends.
        </Text>
        <Button secondary label={monitoringConsent ? 'Monitoring consent granted (tap to decline)' : 'Allow monitoring for this trip'}
          disabled={busy || loading} onPress={() => setConsentedRoute(monitoringConsent ? null : consentKey)} />
      </View>}
      {origin && destination && (selected || candidates) && (
        (!manual && selected && !tripId && !monitoringConsent)
          ? <Button label={mapsFailed ? 'Retry Google Maps' : 'Open Maps without monitoring'}
              disabled={busy || loading} onPress={() => void continueInMaps(false, true)} />
          : <Button label={mapsFailed ? 'Retry Google Maps' : selected ? 'Continue in Google Maps' : 'Open directions only'}
              disabled={busy || loading} onPress={() => void continueInMaps(false, false)} />
      )}
      {monitoringConsent && !manual && selected && !tripId && !mapsFailed &&
        <Button secondary label="Open Maps without monitoring" disabled={busy || loading}
          onPress={() => void continueInMaps(false, true)} />}
      {mapsFailed && <Button secondary label="Open directions in browser" disabled={busy}
        onPress={() => void continueInMaps(true)} />}
      {origin && destination && !candidates && !loading && <Button secondary label="Retry routes"
        onPress={() => { setMessage(''); setReload(n => n + 1); }} />}
      {destination && selected?.pattern_id && (saved?.placeId !== destination.place_id || saved.pattern !== selected.pattern_id) && <Button secondary label="Save commute"
        onPress={() => {
          if (!selected.pattern_id) return;
          const preference = { placeId: destination.place_id, pattern: selected.pattern_id };
          setSaved(preference);
          void SecureStore.setItemAsync(preferenceKey, JSON.stringify(preference)).catch(() => {});
        }} />}
      {!destination && saved && <Button secondary label="Open saved commute" onPress={() => void reopen(saved.placeId)} />}
      {!destination && recent.length > 0 && <Button secondary label="Use last destination" onPress={() => void reopen(recent[0])} />}
      {(saved || recent.length > 0) && !destination && <Button secondary label="Clear saved destinations" onPress={() => {
        setSaved(null);
        setRecent([]);
        void Promise.all([SecureStore.deleteItemAsync(recentKey), SecureStore.deleteItemAsync(preferenceKey)]).catch(() => {});
      }} />}
      {manual && tripId && <Text style={styles.status}>Preview saved</Text>}
      {(activeTripId || monitoring?.lifecycle === 'STOPPED') && <View style={styles.card}>
        <Text accessibilityLiveRegion="polite" style={styles.status}>{
          monitorUnavailable ? 'Monitoring status unavailable' :
          monitoring?.lifecycle === 'STOPPED' ? 'Monitoring stopped' :
          monitoring?.lifecycle === 'COMPLETED' || monitoring?.lifecycle === 'EXPIRED' ? 'Monitoring ended' :
          nativeStatus?.permissionRevoked || monitoring?.monitoring_reason === 'RIDER_PERMISSION_REVOKED'
            ? 'Location permission turned off · monitoring paused' :
          monitoring?.monitoring_reason === 'ON_TRAIN_COMPARISON_PENDING_4B'
            ? (monitoring?.rider_phase === 'RIDING' ? 'Riding · pre-boarding alerts paused' :
               monitoring?.rider_phase === 'POSSIBLY_RIDING' ? 'Possibly riding · train uncertain' :
               monitoring?.rider_phase === 'BOARDING_UNCERTAIN' ? 'Departure window passed · train uncertain' :
               monitoring?.rider_phase === 'NEAR_STATION' ? 'Near boarding station' :
               monitoring?.rider_phase === 'APPROACHING_TRANSFER' ? 'Approaching transfer' :
               monitoring?.rider_phase === 'TRANSFERRING' ? 'At transfer station' : 'Tracking journey progress') :
          monitoring?.monitoring_health === 'PAUSED' ? 'Waiting for rider evidence' :
          monitoring?.monitoring_reason === 'ROUTE_CONTEXT_UNAVAILABLE' ? 'Confirm a fresh route to resume timing' :
          monitoring?.monitoring_health === 'DEGRADED' ? 'Transit timing temporarily unavailable' :
          monitoring?.monitoring_health === 'EVALUATING' ? 'Checking transit conditions' : 'Checking monitoring status'
        }</Text>
        {(nativeStatus?.bufferedCount ?? 0) > 0 && (
          <Text style={styles.body}>{nativeStatus!.bufferedCount} location update(s) buffered for upload</Text>
        )}
        {monitoring?.confirmation_prompt && monitoring.lifecycle === 'ACTIVE' && (
          <View style={{ gap: 8 }}>
            <Text style={styles.strong}>{monitoring.confirmation_prompt.label}</Text>
            <Button label="Yes, I boarded" disabled={busy}
              onPress={() => void answerConfirmation(monitoring.confirmation_prompt!, true)} />
            <Button secondary label="Not yet / Dismiss" disabled={busy}
              onPress={() => void answerConfirmation(monitoring.confirmation_prompt!, false)} />
          </View>
        )}
        {activeTripId && (!monitoring?.lifecycle || monitoring.lifecycle === 'ACTIVE') &&
          <Button secondary label="Stop monitoring" disabled={stopping || busy} onPress={() => void stopMonitoring()} />}
      </View>}
    </>}
    {internalTools && (tripId || activeTripId) && <Button secondary label="Inspect shadow evaluation"
      onPress={() => void inspectAssessment()} />}
    {internalTools && assessment && assessment.trip_id === (tripId ?? activeTripId) && <View style={styles.card}>
      <Text style={styles.strong}>Shadow evaluation · {assessment.evaluation_status}</Text>
      <Text selectable style={styles.body}>{assessment.trip_id}{'\n'}Stay · {assessment.reference_id}</Text>
      {assessment.evaluation && <Text selectable style={styles.body}>
        {JSON.stringify({
          cutoff: assessment.evaluation.cutoff,
          rawSeconds: assessment.evaluation.raw_estimates_seconds,
          adjustedSeconds: assessment.evaluation.adjusted_estimates_seconds,
          historicalEndpoints: assessment.evaluation.historical_endpoint_counts,
          advice: assessment.evaluation.advice,
          notification: assessment.evaluation.notification,
          reasons: assessment.evaluation.route_evidence,
        }, null, 2)}
      </Text>}
    </View>}
    {!!message && <Text accessibilityRole="alert" style={styles.body}>{message}</Text>}
    <Button secondary label="Try the Times Square demo" onPress={onDemo} />
    {internalTools && <Button secondary label="Developer tools" onPress={() => router.push('/demo')} />}
    {credential && internalTools && <Button secondary label="Controlled notification test" onPress={() => router.push('/controlled')} />}
    {credential && internalTools && <Button secondary label="Pilot settings" onPress={() => router.push('/live')} />}
  </Page>;
}
