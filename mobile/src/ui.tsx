import type { ReactNode } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { Decision, Instruction } from './domain';
import { minutes } from './domain';

export function Page({ children, adjustForKeyboard = false }: { children: ReactNode; adjustForKeyboard?: boolean }) {
  return <SafeAreaView style={styles.page}><ScrollView contentContainerStyle={styles.content}
    automaticallyAdjustKeyboardInsets={adjustForKeyboard} keyboardShouldPersistTaps="handled">{children}</ScrollView></SafeAreaView>;
}
export function Button({ label, onPress, secondary = false, disabled = false }: {
  label: string; onPress: () => void; secondary?: boolean; disabled?: boolean;
}) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled}
    onPress={onPress} style={({ pressed }) => [styles.button, secondary && styles.secondary,
      (pressed || disabled) && styles.dim]}>
    <Text style={[styles.buttonText, secondary && styles.secondaryText]}>{label}</Text>
  </Pressable>;
}
export function Instructions({ legs }: { legs: Instruction[] }) {
  return legs.map((leg, index) => <View key={index} style={styles.leg}>
    <Text style={styles.badge}>{leg.line}</Text>
    <View style={styles.legText}>
      <Text style={styles.strong}>Board at {leg.station}</Text>
      {!!leg.direction && <Text style={styles.body}>{leg.direction}</Text>}
      <Text style={styles.body}>Get off at {leg.exit}</Text>
    </View>
  </View>);
}
const headings = {
  SWITCH: 'Switch routes', STAY: 'Keep your route', MONITOR: 'Still monitoring',
  UNDETERMINED: 'Comparison unavailable', NOT_APPLICABLE: 'Select a route to compare',
};
export function DecisionCard({ decision }: { decision: Decision }) {
  return <View style={styles.card}>
    <Text accessibilityRole="header" style={styles.heading}>{headings[decision.action]}</Text>
    {decision.action === 'SWITCH' && <>
      <Text style={styles.saving}>
        {decision.seconds !== null && decision.seconds > 0 && decision.seconds < 30
          ? 'Under 1 min estimated savings'
          : decision.seconds !== null ? `${minutes(decision.seconds)} estimated savings` : 'Savings unavailable'}
      </Text>
      <Instructions legs={decision.instructions} />
    </>}
    <Text style={styles.body}>Current route · {minutes(decision.stay)}</Text>
    {decision.alternative !== null && <Text style={styles.body}>Alternative · {minutes(decision.alternative)}</Text>}
    <Text style={styles.body}>{decision.reason}</Text>
    {!decision.complete && <Text style={styles.body}>Some supplied routes could not be assessed.</Text>}
  </View>;
}
export const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: '#f7f6f2' },
  content: { paddingHorizontal: 22, paddingVertical: 24, gap: 16 },
  brandRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  brandMark: { color: '#fff', backgroundColor: '#a74025', borderRadius: 12, overflow: 'hidden',
    fontSize: 25, fontWeight: '800', paddingHorizontal: 10, paddingVertical: 4 },
  homeTitle: { fontSize: 33, lineHeight: 39 },
  accent: { color: '#a74025' },
  status: { color: '#1c664c', fontSize: 17, fontWeight: '700' },
  lineBadge: { borderRadius: 18, overflow: 'hidden', minWidth: 34, textAlign: 'center',
    paddingVertical: 5, paddingHorizontal: 8, fontSize: 18, fontWeight: '800' },
  nLine: { backgroundColor: '#fccc0a', color: '#1f2421' },
  sevenLine: { backgroundColor: '#b933ad', color: '#ffffff' },
  brand: { fontSize: 17, fontWeight: '800', color: '#a74025' },
  title: { fontSize: 38, lineHeight: 43, fontWeight: '800', color: '#1f2421' },
  heading: { fontSize: 26, fontWeight: '800', color: '#1f2421' },
  strong: { fontSize: 17, fontWeight: '700', color: '#1f2421' },
  body: { fontSize: 16, lineHeight: 23, color: '#4b534d' },
  saving: { color: '#1c664c', fontSize: 21, fontWeight: '800' },
  card: { backgroundColor: '#ffffff', borderRadius: 22, padding: 19, gap: 10,
    borderWidth: 1, borderColor: '#e4e3dc' },
  button: { minHeight: 48, justifyContent: 'center', alignItems: 'center',
    paddingVertical: 13, paddingHorizontal: 12, borderRadius: 14, backgroundColor: '#202723' },
  secondary: { backgroundColor: '#f5ebe3' },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '700', textAlign: 'center' },
  secondaryText: { color: '#242924' },
  dim: { opacity: 0.55 },
  leg: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  legText: { flex: 1 },
  badge: { color: '#322317', backgroundColor: '#ffb698', borderRadius: 12,
    paddingHorizontal: 9, paddingVertical: 5, overflow: 'hidden', fontWeight: '800' },
  input: { backgroundColor: '#fff', minHeight: 48, borderRadius: 12, padding: 12, fontSize: 16, color: '#202723' },
});
