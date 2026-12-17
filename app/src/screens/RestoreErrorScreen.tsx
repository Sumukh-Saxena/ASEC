import React, { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Button } from '../components/Button';
import { spacing } from '../theme/tokens';
import { NETWORK_MESSAGE } from './messages';

export interface RestoreErrorScreenProps {
  onRetry: () => Promise<void> | void;
  onSignOut: () => Promise<void> | void;
}

/**
 * App-start retry state. The app deliberately does not store a role or
 * verticals it wrote itself, so a network failure on GET /me shows this screen
 * instead of an offline home with stale authority data.
 */
export function RestoreErrorScreen({
  onRetry,
  onSignOut,
}: RestoreErrorScreenProps) {
  const [busy, setBusy] = useState(false);

  const retry = async () => {
    setBusy(true);
    try {
      await onRetry();
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.screen}>
      <Text style={styles.title}>Could not load your profile</Text>
      <Text style={styles.body}>{NETWORK_MESSAGE}</Text>

      <Button label="Retry" loading={busy} onPress={retry} />

      <Button
        label="Sign out"
        variant="secondary"
        disabled={busy}
        onPress={onSignOut}
        style={styles.signOutButton}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    justifyContent: 'center',
    padding: 24,
    backgroundColor: '#ffffff',
  },
  title: {
    fontSize: 24,
    fontWeight: '700',
    color: '#111827',
    marginBottom: 12,
  },
  body: {
    fontSize: 16,
    color: '#374151',
    marginBottom: 24,
  },
  signOutButton: {
    marginTop: spacing.md,
  },
});
