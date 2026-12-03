import { Redirect, Stack } from 'expo-router';
import { useState } from 'react';
import { Text, View } from 'react-native';
import { internalTools } from '../internal';
import { demoDecision, scenarios } from '../demo';
import { Button, DecisionCard, Instructions, Page, styles } from '../ui';

export default function Demo() {
  return internalTools ? <DeveloperDemo /> : <Redirect href="/" />;
}

function DeveloperDemo() {
  const [index, choose] = useState(0);
  const [phase, setPhase] = useState<'SETUP' | 'MONITORING' | 'DECISION' | 'STAY' | 'SWITCH' | 'EXPIRED'>('SETUP');
  const [showScenarios, setShowScenarios] = useState(false);
  const [maps, setMaps] = useState(false);
  const decision = demoDecision(index);
  function reset() {
    setPhase('SETUP');
    setMaps(false);
  }
  return <Page>
    <Stack.Screen options={{ title: 'Offline demo' }} />
    <Text style={styles.brand}>Demo · simulated trip</Text>
    {phase === 'SETUP' && <>
      <Text accessibilityRole="header" style={styles.title}>Your commute</Text>
      <View style={styles.card}>
        <Text style={styles.strong}>{scenarios[index]}</Text>
        <Button secondary label={showScenarios ? 'Close scenarios' : 'Choose a scenario'}
          onPress={() => setShowScenarios(!showScenarios)} />
        {showScenarios && scenarios.map((title, scenario) =>
          <Button key={title} secondary label={title} onPress={() => { choose(scenario); setShowScenarios(false); }} />)}
      </View>
      <Button label="Start monitoring" onPress={() => setPhase('MONITORING')} />
    </>}
    {phase !== 'SETUP' && <>
      {phase === 'MONITORING' && <View style={styles.card}>
        <Text style={styles.heading}>Monitoring your route</Text>
        <Text style={styles.body}>Waiting for a simulated update.</Text>
        <Button label="Show next update" onPress={() => setPhase('DECISION')} />
      </View>}
      {phase === 'DECISION' && <>
        <DecisionCard decision={decision} />
        {(decision.action === 'SWITCH' || decision.action === 'STAY') &&
          <Button secondary label="Stay on my route" onPress={() => setPhase('STAY')} />}
        {decision.action === 'SWITCH' && <>
          <Button label="Select alternative" onPress={() => setPhase('SWITCH')} />
          <Button secondary label="Simulate a late alert" onPress={() => setPhase('EXPIRED')} />
        </>}
        <Button secondary label="Dismiss update" onPress={() => setPhase('MONITORING')} />
      </>}
      {phase === 'EXPIRED' && <Text accessibilityRole="alert" style={styles.heading}>This decision has expired.</Text>}
      {phase === 'STAY' && <View style={styles.card}>
        <Text style={styles.heading}>Keeping your route</Text>
        <Text style={styles.body}>Monitoring continues. This simulated delay is muted.</Text>
      </View>}
      {phase === 'SWITCH' && <View style={styles.card}>
        <Text style={styles.heading}>Alternative selected</Text>
        <Instructions legs={decision.instructions} />
        <Button secondary label="Preview Maps handoff" onPress={() => setMaps(true)} />
        {maps && <Text style={styles.body}>Maps is unavailable in this offline scenario. Keep the instructions open here.</Text>}
      </View>}
      <Button secondary label="Stop monitoring and reset" onPress={reset} />
    </>}
  </Page>;
}
