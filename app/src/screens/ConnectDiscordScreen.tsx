import React, { useState } from 'react';
import { Linking, StyleSheet, Text, View } from 'react-native';
import { Button } from '../components/Button';
import { messageForApiError } from './messages';

export interface ConnectDiscordScreenProps {
  startDiscordLink: () => Promise<{ authorize_url: string }>;
  onSkip: () => void;
}

/**
 * Optional Connect Discord onboarding step (OD-F-5, FR-UI-10).
 * Always skippable with a permanent warning that the user may miss task updates.
 * No self-service disconnect or overwrite is offered.
 */
export function ConnectDiscordScreen({
  startDiscordLink,
  onSkip,
}: ConnectDiscordScreenProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleConnect = async () => {
    setBusy(true);
    setError(null);
    try {
      const { authorize_url } = await startDiscordLink();
      await Linking.openURL(authorize_url);
    } catch (caught) {
      setError(messageForApiError(caught));
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.container}>
      <Text style={styles.title}>Connect Discord (Optional)</Text>
      <Text style={styles.warning} accessibilityRole="alert">
        If you skip connecting Discord, you may miss task updates. Linking is
        optional and you can continue without it.
      </Text>

      {error ? (
        <Text accessibilityRole="alert" style={styles.error}>
          {error}
        </Text>
      ) : null}

      <Button
        label="Connect Discord"
        loading={busy}
        onPress={handleConnect}
      />
      <View style={styles.skip}>
        <Button
          label="Skip for now"
          variant="secondary"
          disabled={busy}
          onPress={onSkip}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', padding: 24, backgroundColor: '#ffffff' },
  title: { fontSize: 24, fontWeight: '700', color: '#111827', marginBottom: 12 },
  warning: {
    fontSize: 14,
    color: '#92400e',
    backgroundColor: '#fef3c7',
    padding: 12,
    borderRadius: 8,
    marginBottom: 20,
  },
  error: { color: '#b91c1c', fontSize: 14, marginBottom: 12 },
  skip: { marginTop: 12 },
});
