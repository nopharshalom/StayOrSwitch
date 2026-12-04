import { useEffect, useState } from 'react';
import { Button, ScrollView, Text, View } from 'react-native';
import * as Notifications from 'expo-notifications';
import * as SecureStore from 'expo-secure-store';
import { apiBaseUrl } from '../api';
import { controlled, controlledEnvironment, registerControlledCategory } from '../controlled';
import { internalTools } from '../internal';

type Snapshot = {
  id: string; installation: string; expires: number; stopped?: boolean; status?: string; action?: string;
  notification?: { currentLine: string; alternativeLine: string; stayMinutes: number;
    switchMinutes: number; station: string; direction: string; destination: string; deadline: number };
};

export default function ControlledScreen() {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    let mounted = true;
    async function refresh() {
      const json = await controlled?.readControlled();
      if (mounted) {
        setSnapshot(json ? JSON.parse(json) : undefined);
        setNow(Date.now() / 1000);
      }
    }
    void refresh().catch(() => {});
    const timer = setInterval(() => { void refresh().catch(() => {}); }, 1000);
    return () => { mounted = false; clearInterval(timer); };
  }, []);

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setMessage('');
    try { await action(); }
    catch { setMessage('The controlled notification request could not be completed.'); }
    finally { setBusy(false); }
  }

  async function start() {
    const bearer = await SecureStore.getItemAsync('pilot-credential');
    if (!bearer || !apiBaseUrl || !controlled) {
      setMessage('Connect to the authorized pilot backend first.');
      return;
    }
    await registerControlledCategory();
    const permissions = await Notifications.requestPermissionsAsync();
    if (!permissions.granted) {
      setMessage('Allow notifications before enrolling.');
      return;
    }
    const device = controlledEnvironment ? await Notifications.getDevicePushTokenAsync() : null;
    await controlled.enrollControlled(apiBaseUrl, bearer, device ? String(device.data) : null,
      controlledEnvironment ?? 'development');
  }

  const active = snapshot && !snapshot.stopped && snapshot.expires > now;
  const notice = active && snapshot?.notification;
  return <ScrollView contentContainerStyle={{ padding: 24, gap: 14 }}>
    <Text accessibilityRole="header" style={{ fontSize: 24, fontWeight: '700' }}>StayOrSwitch test</Text>
    <Text>Synthetic Times Square recommendation for notification testing.</Text>
    {message ? <Text accessibilityRole="alert">{message}</Text> : null}
    {notice && <View style={{ gap: 6 }}>
      <Text>{notice.station} · {notice.direction}</Text>
      <Text>{notice.currentLine} Stay · {notice.stayMinutes} min</Text>
      <Text>{notice.alternativeLine} Switch · {notice.switchMinutes} min</Text>
      <Text>{notice.destination}</Text>
      {notice.deadline <= now && <Text>This recommendation expired.</Text>}
    </View>}
    {snapshot?.status && <Text>{({
      local_choice: 'Stay recorded on this device.',
      accepted: 'Stay received by the backend.',
      local_only: 'Stay recorded on this device. The backend declined the receipt.',
      retry_required: 'Maps did not open. You can retry while the recommendation is valid.',
      handoff_claimed: 'Maps handoff was initiated.',
      opened: 'Maps opened.',
      authorization_ended: 'The backend could not authorize this recommendation.',
    } as Record<string, string>)[snapshot.status]}</Text>}
    {notice && notice.deadline > now && !snapshot?.action && <View>
      <Button title="Stay" disabled={busy} onPress={() => void run(async () => { await controlled?.chooseControlled('STAY'); })} />
      <Button title="Switch" disabled={busy} onPress={() => void run(async () => { await controlled?.chooseControlled('SWITCH'); })} />
    </View>}
    {notice && notice.deadline > now && snapshot?.status === 'retry_required' && <View>
      <Button title="Retry Switch" disabled={busy} onPress={() => void run(async () => { await controlled?.retryControlled(false); })} />
      <Button title="Open transit directions in browser" disabled={busy}
        onPress={() => void run(async () => { await controlled?.retryControlled(true); })} />
    </View>}
    {internalTools && active && <View style={{ gap: 8 }}>
      <Text selectable>Installation {snapshot.installation}</Text>
      <Text selectable>Session {snapshot.id}</Text>
      <Button title="Stop test" disabled={busy} onPress={() => void run(async () => { await controlled?.stopControlled(false); })} />
    </View>}
    {internalTools && snapshot && !snapshot.stopped && <Button title="Disable test notifications" disabled={busy}
      onPress={() => void run(async () => { await controlled?.stopControlled(true); })} />}
    {internalTools && !active && <Button title="Opt in to a test" disabled={busy} onPress={() => void run(start)} />}
  </ScrollView>;
}
