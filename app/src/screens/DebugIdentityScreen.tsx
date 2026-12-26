import React, { useState } from 'react';
import { ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import type { SyntheticIdentity } from '../config';
import { Button } from '../components/Button';

interface Props {
  identities: SyntheticIdentity[];
  festivalName?: string;
  signIn: (rollNumber: string, secret: string) => Promise<void>;
}

export function DebugIdentityScreen({ identities, festivalName, signIn }: Props) {
  const [secret, setSecret] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const groups = new Map<string, SyntheticIdentity[]>();
  for (const identity of identities) {
    const group = [identity.role, ...identity.verticals].join(' · ');
    const people = groups.get(group) ?? [];
    people.push(identity);
    groups.set(group, people);
  }

  const submit = async () => {
    if (!selected || !secret || busy) {
      return;
    }
    setBusy(true);
    setFailed(false);
    try {
      await signIn(selected, secret);
    } catch {
      setFailed(true);
    } finally {
      setSecret('');
      setBusy(false);
    }
  };

  return (
    <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
      <Text accessibilityRole="header" style={styles.title}>Debug · Synthetic identities</Text>
      {festivalName ? <Text>{festivalName}</Text> : null}
      <TextInput
        accessibilityLabel="Development secret"
        placeholder="Development secret"
        autoCapitalize="none"
        autoComplete="off"
        autoCorrect={false}
        secureTextEntry
        value={secret}
        onChangeText={setSecret}
        style={styles.input}
      />
      {failed ? <Text accessibilityRole="alert">Sign-in failed. Check the sandbox and secret.</Text> : null}
      <Button label="Sign in as selected identity" onPress={submit} loading={busy}
        disabled={!selected || !secret} />
      {[...groups].map(([group, people]) => (
        <View style={styles.group} key={group}>
          <Text accessibilityRole="header" style={styles.heading}>{group}</Text>
          {people.map((person) => (
            <Button
              key={person.rollNumber}
              label={person.rollNumber === selected ? `Selected · ${person.name}` : person.name}
              onPress={() => setSelected(person.rollNumber)}
              disabled={busy}
            />
          ))}
        </View>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  content: { padding: 24, gap: 12 },
  title: { fontSize: 22, fontWeight: '700' },
  input: { borderWidth: 1, borderColor: '#64748b', borderRadius: 8, padding: 12 },
  group: { gap: 8 },
  heading: { fontSize: 16, fontWeight: '600' },
});
