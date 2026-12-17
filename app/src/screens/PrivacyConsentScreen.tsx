import React, { useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { PrivacyNoticeResponse } from '../api/contract';
import { Button } from '../components/Button';
import { spacing } from '../theme/tokens';

export interface PrivacyConsentScreenProps {
  notice?: PrivacyNoticeResponse;
  error?: boolean;
  onAccept?: () => Promise<void> | void;
  onRetry?: () => Promise<void> | void;
  onSignOut: () => Promise<void> | void;
}

export function PrivacyConsentScreen({ notice, error = false, onAccept, onRetry, onSignOut }: PrivacyConsentScreenProps) {
  const [busy, setBusy] = useState(false);
  const run = async (action?: () => Promise<void> | void) => {
    if (!action || busy) return;
    setBusy(true);
    try { await action(); } finally { setBusy(false); }
  };

  if (error || !notice) {
    return (
      <View style={styles.screen}>
        <Text style={styles.title}>Could not check privacy consent</Text>
        <Text style={styles.body}>You must resolve the current privacy notice before using the app. Check your connection and retry.</Text>
        <Button
          label="Retry"
          loading={busy}
          onPress={() => run(onRetry)}
        />
        <Button
          label="Sign out"
          variant="secondary"
          disabled={busy}
          onPress={() => run(onSignOut)}
          style={styles.secondaryButton}
        />
      </View>
    );
  }

  return (
    <View style={styles.screen}>
      <Text style={styles.title}>Privacy notice</Text>
      <ScrollView style={styles.notice} accessibilityLabel="Privacy notice text">
        <Text selectable>{notice.text}</Text>
      </ScrollView>
      <Button
        label="I agree and continue"
        loading={busy}
        onPress={() => run(onAccept)}
      />
      <Button
        label="Sign out"
        variant="secondary"
        disabled={busy}
        onPress={() => run(onSignOut)}
        style={styles.secondaryButton}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, justifyContent: 'center', padding: 24, backgroundColor: '#ffffff' },
  title: { fontSize: 24, fontWeight: '700', color: '#111827', marginBottom: 16 },
  body: { fontSize: 16, color: '#374151', marginBottom: 24 },
  notice: { maxHeight: '65%', borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, padding: 16, marginBottom: 20 },
  secondaryButton: { marginTop: spacing.md },
});
