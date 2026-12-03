import { useEffect, useRef, useState, type ReactNode } from 'react';
import {
  AccessibilityInfo, Animated, Dimensions, Easing, PanResponder, Pressable, ScrollView, StyleSheet, Text, View,
  type StyleProp, type ViewStyle,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { Decision, Instruction } from './domain';
import { minutes } from './domain';

// Stay/Switch design tokens from the Figma file (MTA palette and type).
export const colors = {
  page: '#f7f6f2',
  ink: '#182820',
  muted: '#69736d',
  line: '#e4e3dc',
  blue: '#0039a6',
  red: '#ee352e',
  yellow: '#fccc0a',
  purple: '#b933ad',
  green: '#00933c',
  orange: '#ff6319',
  lightBlue: '#2c7bd6',
  grey: '#a7a9ac',
  brown: '#996633',
  black: '#111111',
  chip: '#d9ebc9',
  chipText: '#246c45',
};
export const fonts = {
  display: 'SofiaSansCondensed_900Black',
  body: 'Inter_400Regular',
  semibold: 'Inter_600SemiBold',
  bold: 'Inter_700Bold',
};

// MTA route colors. Unknown lines fall back to grey.
const routeColors: Record<string, [string, string]> = {
  N: [colors.yellow, colors.black], Q: [colors.yellow, colors.black], R: [colors.yellow, colors.black],
  W: [colors.yellow, colors.black], 7: [colors.purple, '#fff'], 1: [colors.red, '#fff'],
  2: [colors.red, '#fff'], 3: [colors.red, '#fff'], 4: [colors.green, '#fff'], 5: [colors.green, '#fff'],
  6: [colors.green, '#fff'], A: [colors.lightBlue, '#fff'], C: [colors.lightBlue, '#fff'],
  E: [colors.lightBlue, '#fff'], B: [colors.orange, '#fff'], D: [colors.orange, '#fff'],
  F: [colors.orange, '#fff'], M: [colors.orange, '#fff'], L: [colors.grey, '#fff'],
  G: ['#6cbe45', '#fff'], J: [colors.brown, '#fff'], Z: [colors.brown, '#fff'],
};

/** Round MTA route bullet, e.g. the yellow N or purple 7. */
export function Bullet({ line, size = 34, style }: { line: string; size?: number; style?: StyleProp<ViewStyle> }) {
  const [background, text] = routeColors[line.toUpperCase()] ?? [colors.grey, '#fff'];
  return <View accessible accessibilityLabel={`${line} train`}
    style={[{ width: size, height: size, borderRadius: size / 2, backgroundColor: background,
      alignItems: 'center', justifyContent: 'center' }, style]}>
    <Text style={{ fontFamily: fonts.bold, color: text, fontSize: Math.round(size * 0.6), includeFontPadding: false }}>
      {line}
    </Text>
  </View>;
}

const scatter = [
  { line: '1', size: 104, left: -34, top: -10 }, { line: 'R', size: 120, left: 150, top: -58 },
  { line: 'Q', size: 56, left: 300, top: 72 }, { line: '6', size: 88, left: 318, top: 168 },
  { line: 'M', size: 70, left: 30, top: 150 }, { line: 'Z', size: 52, left: 196, top: 110 },
  { line: 'E', size: 58, left: -20, top: 622 }, { line: '5', size: 86, left: 40, top: 680 },
  { line: '3', size: 58, left: 170, top: 760 }, { line: 'B', size: 100, left: 290, top: 600 },
  { line: 'L', size: 56, left: 250, top: 730 }, { line: '2', size: 80, left: 330, top: 790 },
  { line: 'C', size: 64, left: 150, top: 640 },
];

/** Faint scattered route bullets behind blue Stay/Switch screens. */
function Scatter({ opacity }: { opacity: number }) {
  return <View pointerEvents="none" style={StyleSheet.absoluteFill}>
    {scatter.map((item) => <Bullet key={item.line} line={item.line} size={item.size}
      style={{ position: 'absolute', left: item.left, top: item.top, opacity }} />)}
  </View>;
}

/** Full-screen decision flash: blue background with scattered route bullets. */
export function DecisionFlash({ line, title, direction, subtitle, chip, chipColor, chipText, children }: {
  line: string; title: string; direction: 'left' | 'right'; subtitle: string;
  chip: string; chipColor: string; chipText: string; children?: ReactNode;
}) {
  // Slide in from the side the card was swiped toward, like the next card in a stack.
  const [enter] = useState(() => new Animated.Value(0));
  useEffect(() => {
    Animated.spring(enter, { toValue: 1, friction: 7, tension: 60, useNativeDriver: true }).start();
  }, [enter]);
  const from = direction === 'left' ? -1 : 1;
  const motion = {
    opacity: enter,
    transform: [
      { translateX: enter.interpolate({ inputRange: [0, 1], outputRange: [from * 160, 0] }) },
      { rotate: enter.interpolate({ inputRange: [0, 1], outputRange: [`${from * 12}deg`, '0deg'] }) },
      { scale: enter.interpolate({ inputRange: [0, 1], outputRange: [0.85, 1] }) },
    ],
  };
  return <SafeAreaView style={styles.flash}>
    <Scatter opacity={0.5} />
    <ScrollView contentContainerStyle={styles.flashContent}>
      <Animated.View style={[styles.flashInner, motion]}>
        <Text style={styles.flashKicker}>{direction === 'left' ? '←  YOU CHOSE STAY' : 'YOU CHOSE SWITCH  →'}</Text>
        <Bullet line={line} size={140} />
        <Text accessibilityRole="header" style={styles.flashTitle}>{title}</Text>
        <Text style={styles.flashSubtitle}>{subtitle}</Text>
        <View style={[styles.flashChip, { backgroundColor: chipColor }]}>
          <Text style={[styles.flashChipText, { color: chipText }]}>{chip}</Text>
        </View>
        {children}
      </Animated.View>
    </ScrollView>
  </SafeAreaView>;
}

export type SwipeDirection = 'left' | 'right';

/**
 * Dating-app style swipe card. Drag left to Stay, right to Switch. The card tilts
 * with the drag, shows a STAY or SWITCH stamp, and flies off past the threshold.
 * `children` receives `swipe(direction)` so buttons can trigger the same animation.
 * `onSwipe` resolves false when the decision failed, and the card springs back.
 */
export function SwipeCard({ children, onSwipe, disabled = false, stayLabel = 'STAY', switchLabel = 'SWITCH' }: {
  children: (swipe: (direction: SwipeDirection) => void) => ReactNode;
  onSwipe: (direction: SwipeDirection) => Promise<boolean>;
  disabled?: boolean; stayLabel?: string; switchLabel?: string;
}) {
  const latest = useRef({ onSwipe, disabled });
  useEffect(() => { latest.current = { onSwipe, disabled }; }, [onSwipe, disabled]);
  // Built once: the animated values and gesture handlers read the latest props only in events.
  // eslint-disable-next-line react-hooks/refs -- latest.current is read only inside gesture callbacks.
  const [card] = useState(() => {
    const x = new Animated.Value(0);
    const y = new Animated.Value(0);
    const width = Dimensions.get('window').width;
    const threshold = width * 0.28;
    let flying = false;
    const settle = () => {
      Animated.spring(x, { toValue: 0, friction: 6, useNativeDriver: true }).start();
      Animated.spring(y, { toValue: 0, useNativeDriver: true }).start();
    };
    const fling = (direction: SwipeDirection, velocity = 0) => {
      if (flying || latest.current.disabled) return;
      flying = true;
      const target = (direction === 'left' ? -1 : 1) * width * 1.5;
      const done = () => {
        Animated.spring(y, { toValue: 0, useNativeDriver: true }).start();
        latest.current.onSwipe(direction).catch(() => false).then((ok) => {
          if (!ok) { flying = false; settle(); }
        });
      };
      AccessibilityInfo.isReduceMotionEnabled().catch(() => false).then((reduced) => {
        if (reduced) { done(); return; }
        Animated.timing(x, {
          toValue: target, duration: Math.max(180, 320 - Math.abs(velocity) * 60),
          easing: Easing.out(Easing.quad), useNativeDriver: true,
        }).start(done);
      });
    };
    const responder = PanResponder.create({
      onMoveShouldSetPanResponder: (_, g) => !flying && !latest.current.disabled &&
        Math.abs(g.dx) > 8 && Math.abs(g.dx) > Math.abs(g.dy) * 1.2,
      onPanResponderTerminationRequest: () => false,
      onPanResponderMove: (_, g) => { x.setValue(g.dx); y.setValue(g.dy * 0.25); },
      onPanResponderRelease: (_, g) => {
        if (g.dx > threshold || g.vx > 0.8) fling('right', g.vx);
        else if (g.dx < -threshold || g.vx < -0.8) fling('left', g.vx);
        else settle();
      },
      onPanResponderTerminate: settle,
    });
    return {
      x, y, fling, handlers: responder.panHandlers,
      rotate: x.interpolate({ inputRange: [-width, 0, width], outputRange: ['-16deg', '0deg', '16deg'] }),
      stayOpacity: x.interpolate({ inputRange: [-threshold, -20, 0], outputRange: [1, 0, 0], extrapolate: 'clamp' }),
      switchOpacity: x.interpolate({ inputRange: [0, 20, threshold], outputRange: [0, 0, 1], extrapolate: 'clamp' }),
    };
  });
  const { x, y, fling, rotate, stayOpacity, switchOpacity } = card;

  return <Animated.View {...card.handlers}
    accessibilityActions={[{ name: 'stay', label: 'Stay' }, { name: 'switch', label: 'Switch' }]}
    onAccessibilityAction={(event) => fling(event.nativeEvent.actionName === 'stay' ? 'left' : 'right')}
    style={{ transform: [{ translateX: x }, { translateY: y }, { rotate }] }}>
    {children(fling)}
    <Animated.View pointerEvents="none" style={[styles.stamp, styles.stampStay, { opacity: stayOpacity }]}>
      <Text style={[styles.stampText, { color: colors.yellow }]}>{stayLabel}</Text>
    </Animated.View>
    <Animated.View pointerEvents="none" style={[styles.stamp, styles.stampSwitch, { opacity: switchOpacity }]}>
      <Text style={[styles.stampText, { color: '#fff' }]}>{switchLabel}</Text>
    </Animated.View>
  </Animated.View>;
}

export function Page({ children, adjustForKeyboard = false, blue = false }: {
  children: ReactNode; adjustForKeyboard?: boolean; blue?: boolean;
}) {
  return <SafeAreaView edges={blue ? ['left', 'right', 'bottom'] : undefined}
    style={[styles.page, blue && styles.bluePage]}>
    {blue && <Scatter opacity={0.18} />}
    <ScrollView contentContainerStyle={styles.content}
      automaticallyAdjustKeyboardInsets={adjustForKeyboard} keyboardShouldPersistTaps="handled">{children}</ScrollView>
  </SafeAreaView>;
}
export function Button({ label, onPress, secondary = false, disabled = false, color, textColor, style }: {
  label: string; onPress: () => void; secondary?: boolean; disabled?: boolean;
  color?: string; textColor?: string; style?: StyleProp<ViewStyle>;
}) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled}
    onPress={onPress} style={({ pressed }) => [styles.button, secondary && styles.secondary,
      color !== undefined && { backgroundColor: color }, style, (pressed || disabled) && styles.dim]}>
    <Text style={[styles.buttonText, secondary && styles.secondaryText,
      color !== undefined && styles.pillText, textColor !== undefined && { color: textColor }]}>{label}</Text>
  </Pressable>;
}
export function Instructions({ legs }: { legs: Instruction[] }) {
  return legs.map((leg, index) => <View key={index} style={styles.leg}>
    <Bullet line={leg.line} size={30} />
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
  page: { flex: 1, backgroundColor: colors.page },
  content: { paddingHorizontal: 26, paddingVertical: 24, gap: 16 },
  brandRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  homeTitle: { fontSize: 46, lineHeight: 46 },
  accent: { color: colors.blue },
  status: { fontFamily: fonts.semibold, color: colors.chipText, fontSize: 12, alignSelf: 'flex-start',
    backgroundColor: colors.chip, borderRadius: 15, overflow: 'hidden', paddingHorizontal: 12, paddingVertical: 7 },
  brand: { fontFamily: fonts.display, fontSize: 26, color: colors.ink, letterSpacing: -0.26 },
  title: { fontFamily: fonts.display, fontSize: 42, lineHeight: 42, color: colors.ink, letterSpacing: -0.4 },
  heading: { fontFamily: fonts.display, fontSize: 30, lineHeight: 30, color: colors.ink },
  strong: { fontFamily: fonts.semibold, fontSize: 17, color: colors.ink },
  body: { fontFamily: fonts.body, fontSize: 16, lineHeight: 23, color: colors.muted },
  label: { fontFamily: fonts.semibold, fontSize: 11, letterSpacing: 0.6, color: colors.muted },
  saving: { fontFamily: fonts.display, color: colors.green, fontSize: 26 },
  card: { backgroundColor: '#ffffff', borderRadius: 22, padding: 20, gap: 10,
    borderWidth: 1, borderColor: colors.line },
  button: { minHeight: 58, justifyContent: 'center', alignItems: 'center',
    paddingVertical: 14, paddingHorizontal: 16, borderRadius: 29, backgroundColor: colors.ink },
  secondary: { backgroundColor: '#ffffff', borderWidth: 1, borderColor: colors.line },
  buttonText: { fontFamily: fonts.semibold, color: '#fff', fontSize: 16, textAlign: 'center' },
  pillText: { fontFamily: fonts.display, fontSize: 24, color: '#fff' },
  secondaryText: { color: colors.ink },
  dim: { opacity: 0.55 },
  leg: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  legText: { flex: 1 },
  input: { backgroundColor: '#fff', minHeight: 52, borderRadius: 16, paddingHorizontal: 16, paddingVertical: 12,
    fontFamily: fonts.body, fontSize: 16, color: colors.ink, borderWidth: 1, borderColor: colors.line },

  // Alert card (Figma "Swipe card").
  alert: { backgroundColor: colors.blue, borderRadius: 30, borderWidth: 2, borderColor: 'rgba(255,255,255,0.35)', paddingTop: 20, paddingHorizontal: 20, paddingBottom: 18,
    gap: 14, overflow: 'hidden', shadowColor: '#000', shadowOpacity: 0.35, shadowRadius: 20,
    shadowOffset: { width: 0, height: 16 }, elevation: 12 },
  alertHeader: { flexDirection: 'row', alignItems: 'baseline', gap: 8 },
  alertBrand: { fontFamily: fonts.display, fontSize: 24, color: '#fff', letterSpacing: -0.24 },
  alertMeta: { fontFamily: fonts.semibold, fontSize: 13, color: 'rgba(255,255,255,0.7)' },
  delayTag: { alignSelf: 'flex-start', backgroundColor: colors.red, borderRadius: 15, paddingHorizontal: 12, paddingVertical: 1 },
  delayTagText: { fontFamily: fonts.display, fontSize: 15, color: '#fff', letterSpacing: 0.6 },
  alertTitle: { fontFamily: fonts.display, fontSize: 50, lineHeight: 45, color: '#fff', letterSpacing: -0.5 },
  routeRow: { flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  routeArrow: { fontFamily: fonts.bold, fontSize: 22, color: '#fff' },
  routeText: { fontFamily: fonts.semibold, fontSize: 17, color: 'rgba(255,255,255,0.85)', flexShrink: 1 },
  savedBar: { backgroundColor: colors.green, minHeight: 62, borderRadius: 31, paddingHorizontal: 22,
    flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  savedText: { fontFamily: fonts.display, fontSize: 32, color: '#fff' },
  savedDetail: { fontFamily: fonts.semibold, fontSize: 13, color: 'rgba(255,255,255,0.9)' },
  choiceRow: { flexDirection: 'row', gap: 10 },
  choice: { flex: 1, minHeight: 60, borderRadius: 30, paddingHorizontal: 8 },
  alertNote: { fontFamily: fonts.semibold, fontSize: 12, color: 'rgba(255,255,255,0.7)', textAlign: 'center' },
  decoBullet: { position: 'absolute', right: -29, top: -38 },

  // Decision flash (Figma "Decision flash").
  flash: { flex: 1, backgroundColor: colors.blue },
  flashContent: { flexGrow: 1, justifyContent: 'center', paddingHorizontal: 20, paddingVertical: 40 },
  flashInner: { alignItems: 'center', gap: 10 },

  // Blue Stay/Switch pages and swipe stamps.
  bluePage: { backgroundColor: colors.blue },
  onBlue: { color: 'rgba(255,255,255,0.88)' },
  onBlueHeading: { color: '#fff' },
  swipeHint: { fontFamily: fonts.semibold, fontSize: 13, color: 'rgba(255,255,255,0.8)', textAlign: 'center', letterSpacing: 0.4 },
  stamp: { position: 'absolute', top: 84, borderWidth: 4, borderRadius: 14, paddingHorizontal: 14, paddingVertical: 2 },
  stampStay: { right: 22, borderColor: colors.yellow, transform: [{ rotate: '14deg' }] },
  stampSwitch: { left: 22, borderColor: '#fff', backgroundColor: colors.purple, transform: [{ rotate: '-14deg' }] },
  stampText: { fontFamily: fonts.display, fontSize: 44, letterSpacing: 1 },
  flashKicker: { fontFamily: fonts.display, fontSize: 16, color: 'rgba(255,255,255,0.85)', letterSpacing: 1.6 },
  flashTitle: { fontFamily: fonts.display, fontSize: 128, lineHeight: 120, color: '#fff', letterSpacing: -2.56 },
  flashSubtitle: { fontFamily: fonts.display, fontSize: 22, color: '#fff', textAlign: 'center' },
  flashChip: { borderRadius: 22, paddingHorizontal: 18, paddingVertical: 10 },
  flashChipText: { fontFamily: fonts.bold, fontSize: 15, textAlign: 'center' },
  flashPanel: { alignSelf: 'stretch', backgroundColor: '#ffffff', borderRadius: 22, padding: 18, gap: 10, marginTop: 18 },
});
