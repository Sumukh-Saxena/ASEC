import React, { useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';
import { Button } from '../components/Button';
import { ApiError } from '../api/errors';
import { messageForApiError } from './messages';

export interface PhoneOnboardingScreenProps {
  savePhone: (phone: string) => Promise<void>;
  defaultCountryCode?: string;
}

/**
 * Mandatory volunteer phone onboarding step after optional Connect Discord
 * (OD-F-7, FR-ROS-08, FR-UI-11). Defaults to +91.
 */
export function PhoneOnboardingScreen({
  savePhone,
  defaultCountryCode = '+91',
}: PhoneOnboardingScreenProps) {
  const [phone, setPhone] = useState(defaultCountryCode);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    const cleaned = phone.trim().replace(/[\s-]/g, '');
    const normalized = cleaned.startsWith('+')
      ? cleaned
      : cleaned.length === 10 && /^\d+$/.test(cleaned)
        ? `${defaultCountryCode}${cleaned}`
        : `+${cleaned}`;

    if (!/^\+\d{7,15}$/.test(normalized)) {
      setError('Enter a valid phone number.');
      return;
    }

    setBusy(true);
    setError(null);
    try {
      await savePhone(normalized);
    } catch (caught) {
      if (caught instanceof ApiError && caught.kind === 'conflict') {
        setError('That phone number is already in use by another active member.');
      } else {
        setError(messageForApiError(caught));
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.container}>
      <Text style={styles.title}>Enter your phone number</Text>
      <Text style={styles.body}>
        Your team leads use this number to reach you during the fest. Default
        country code is {defaultCountryCode}.
      </Text>

      <TextInput
        accessibilityLabel="Phone number"
        keyboardType="phone-pad"
        onChangeText={setPhone}
        placeholder="+91 98765 43210"
        style={styles.input}
        value={phone}
      />

      {error ? (
        <Text accessibilityRole="alert" style={styles.error}>
          {error}
        </Text>
      ) : null}

      <Button label="Save and continue" loading={busy} onPress={submit} />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', padding: 24, backgroundColor: '#ffffff' },
  title: { fontSize: 24, fontWeight: '700', color: '#111827', marginBottom: 12 },
  body: { fontSize: 15, color: '#374151', marginBottom: 16 },
  input: {
    borderWidth: 1,
    borderColor: '#9ca3af',
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 18,
    color: '#111827',
    marginBottom: 12,
  },
  error: { color: '#b91c1c', fontSize: 14, marginBottom: 12 },
});
