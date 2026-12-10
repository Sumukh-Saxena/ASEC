import React, { useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { PrivacyNoticeResponse } from '../api/contract';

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
        <Pressable accessibilityRole="button" disabled={busy} onPress={() => run(onRetry)} style={styles.button}>
          {busy ? <ActivityIndicator color="#ffffff" /> : <Text style={styles.buttonText}>Retry</Text>}
        </Pressable>
        <Pressable accessibilityRole="button" disabled={busy} onPress={() => run(onSignOut)} style={styles.secondary}>
          <Text style={styles.secondaryText}>Sign out</Text>
        </Pressable>
      </View>
    );
  }

  return (
    <View style={styles.screen}>
      <Text style={styles.title}>Privacy notice</Text>
      <ScrollView style={styles.notice} accessibilityLabel="Privacy notice text">
        <Text selectable>{notice.text}</Text>
      </ScrollView>
      <Pressable accessibilityRole="button" disabled={busy} onPress={() => run(onAccept)} style={styles.button}>
        {busy ? <ActivityIndicator color="#ffffff" /> : <Text style={styles.buttonText}>I agree and continue</Text>}
      </Pressable>
      <Pressable accessibilityRole="button" disabled={busy} onPress={() => run(onSignOut)} style={styles.secondary}>
        <Text style={styles.secondaryText}>Sign out</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, justifyContent: 'center', padding: 24, backgroundColor: '#ffffff' },
  title: { fontSize: 24, fontWeight: '700', color: '#111827', marginBottom: 16 },
  body: { fontSize: 16, color: '#374151', marginBottom: 24 },
  notice: { maxHeight: '65%', borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, padding: 16, marginBottom: 20 },
  button: { minHeight: 48, justifyContent: 'center', alignItems: 'center', backgroundColor: '#1d4ed8', borderRadius: 8, padding: 12 },
  buttonText: { color: '#ffffff', fontSize: 16, fontWeight: '600' },
  secondary: { alignItems: 'center', padding: 12, marginTop: 8 },
  secondaryText: { color: '#1d4ed8', fontSize: 16, fontWeight: '600' },
});
