import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import {
  EMPTY_ROLL_MESSAGE,
  NEUTRAL_CODE_MESSAGE,
  RESEND_NEUTRAL_GUIDANCE,
  messageForRequestFailure,
  messageForVerifyFailure,
} from './messages';
import { ApiError } from '../api/errors';

export { NEUTRAL_CODE_MESSAGE } from './messages';

export interface SignInFlowProps {
  requestCode: (rollNumber: string) => Promise<void>;
  verifyCode: (rollNumber: string, code: string) => Promise<void>;
}

interface RollNumberStepProps {
  requestCode: SignInFlowProps['requestCode'];
  onSent: (rollNumber: string) => void;
}

function RollNumberStep({ requestCode, onSent }: RollNumberStepProps) {
  const [rollNumber, setRollNumber] = useState('');
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    const trimmed = rollNumber.trim();
    if (trimmed === '') {
      setMessage(EMPTY_ROLL_MESSAGE);
      return;
    }

    setBusy(true);
    setMessage(null);
    try {
      await requestCode(trimmed);
      onSent(trimmed);
    } catch (error) {
      setMessage(messageForRequestFailure(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.screen}>
      <Text style={styles.title}>ASEC sign in</Text>
      <Text style={styles.body}>Enter your institute roll number.</Text>

      <TextInput
        accessibilityLabel="Roll number"
        autoCapitalize="none"
        autoCorrect={false}
        editable={!busy}
        onChangeText={setRollNumber}
        onSubmitEditing={submit}
        placeholder="Roll number"
        returnKeyType="send"
        style={styles.input}
        value={rollNumber}
      />

      {message ? (
        <Text accessibilityRole="alert" style={styles.error}>
          {message}
        </Text>
      ) : null}

      <Pressable
        accessibilityRole="button"
        accessibilityState={{ disabled: busy }}
        disabled={busy}
        onPress={submit}
        style={[styles.button, busy ? styles.buttonDisabled : null]}
      >
        {busy ? (
          <ActivityIndicator color="#ffffff" />
        ) : (
          <Text style={styles.buttonText}>Send code</Text>
        )}
      </Pressable>
    </View>
  );
}

interface CodeStepProps {
  rollNumber: string;
  verifyCode: SignInFlowProps['verifyCode'];
  requestCode: SignInFlowProps['requestCode'];
  onDifferentRollNumber: () => void;
}

function CodeStep({
  rollNumber,
  verifyCode,
  requestCode,
  onDifferentRollNumber,
}: CodeStepProps) {
  const [code, setCode] = useState('');
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [resendMessage, setResendMessage] = useState<string | null>(null);
  const [resendSeconds, setResendSeconds] = useState(30);

  useEffect(() => {
    if (resendSeconds <= 0) {
      return undefined;
    }
    const timer = setTimeout(
      () => setResendSeconds((seconds) => Math.max(0, seconds - 1)),
      1_000,
    );
    return () => clearTimeout(timer);
  }, [resendSeconds]);

  const canSubmit = code.length === 6 && !busy;

  const changeCode = (value: string) => {
    setCode(value.replace(/\D/g, '').slice(0, 6));
  };

  const submit = async () => {
    if (!canSubmit) {
      return;
    }

    setBusy(true);
    setMessage(null);
    try {
      await verifyCode(rollNumber, code);
    } catch (error) {
      setMessage(messageForVerifyFailure(error));
    } finally {
      setBusy(false);
    }
  };

  const resend = async () => {
    if (busy || resendSeconds > 0) {
      return;
    }
    setBusy(true);
    setResendSeconds(30);
    setResendMessage(null);
    try {
      await requestCode(rollNumber);
      setResendMessage(RESEND_NEUTRAL_GUIDANCE);
    } catch (error) {
      // RATE_LIMITED is specific to an active roster entry in the current API.
      // Render the same neutral guidance as success to preserve FR-ROS-03.
      setResendMessage(
        error instanceof ApiError && error.kind === 'rate_limited'
          ? RESEND_NEUTRAL_GUIDANCE
          : messageForRequestFailure(error),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.screen}>
      <Text style={styles.title}>Enter code</Text>
      <Text style={styles.body}>{NEUTRAL_CODE_MESSAGE}</Text>
      <Text style={styles.meta}>Roll number: {rollNumber}</Text>

      <TextInput
        accessibilityLabel="Six-digit code"
        autoComplete="one-time-code"
        editable={!busy}
        keyboardType="number-pad"
        maxLength={6}
        onChangeText={changeCode}
        onSubmitEditing={submit}
        placeholder="123456"
        returnKeyType="done"
        style={styles.input}
        value={code}
      />

      {message ? (
        <Text accessibilityRole="alert" style={styles.error}>
          {message}
        </Text>
      ) : null}

      <Pressable
        accessibilityRole="button"
        accessibilityState={{ disabled: !canSubmit }}
        disabled={!canSubmit}
        onPress={submit}
        style={[styles.button, !canSubmit ? styles.buttonDisabled : null]}
      >
        {busy ? (
          <ActivityIndicator color="#ffffff" />
        ) : (
          <Text style={styles.buttonText}>Verify code</Text>
        )}
      </Pressable>

      {resendMessage ? (
        <Text accessibilityRole="alert" style={styles.meta}>
          {resendMessage}
        </Text>
      ) : null}
      {resendSeconds > 0 ? (
        <Text testID="resend-cooldown" style={styles.meta}>
          Resend available in {resendSeconds} seconds
        </Text>
      ) : null}
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ disabled: busy || resendSeconds > 0 }}
        disabled={busy || resendSeconds > 0}
        onPress={() => resend().catch(() => undefined)}
        testID="resend-code"
        style={[
          styles.linkButton,
          busy || resendSeconds > 0 ? styles.buttonDisabled : null,
        ]}
      >
        <Text style={styles.linkText}>
          {resendSeconds > 0 ? `Resend code (${resendSeconds}s)` : 'Resend code'}
        </Text>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        disabled={busy}
        onPress={onDifferentRollNumber}
        style={styles.linkButton}
      >
        <Text style={styles.linkText}>Use a different roll number</Text>
      </Pressable>
    </View>
  );
}

/**
 * The two sign-in states: roll number entry, then code entry. The signed-in
 * home is a third state owned by the session controller.
 */
export function SignInFlow({ requestCode, verifyCode }: SignInFlowProps) {
  const [rollNumber, setRollNumber] = useState<string | null>(null);

  if (rollNumber === null) {
    return (
      <RollNumberStep
        requestCode={requestCode}
        onSent={(value) => setRollNumber(value)}
      />
    );
  }

  return (
    <CodeStep
      rollNumber={rollNumber}
      requestCode={requestCode}
      verifyCode={verifyCode}
      onDifferentRollNumber={() => setRollNumber(null)}
    />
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
    fontSize: 26,
    fontWeight: '700',
    color: '#111827',
    marginBottom: 12,
  },
  body: {
    fontSize: 16,
    color: '#374151',
    marginBottom: 16,
  },
  meta: {
    fontSize: 14,
    color: '#6b7280',
    marginBottom: 12,
  },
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
  error: {
    color: '#b91c1c',
    fontSize: 14,
    marginBottom: 12,
  },
  button: {
    backgroundColor: '#1d4ed8',
    borderRadius: 8,
    paddingVertical: 12,
    alignItems: 'center',
  },
  buttonDisabled: {
    backgroundColor: '#93c5fd',
  },
  buttonText: {
    color: '#ffffff',
    fontSize: 16,
    fontWeight: '600',
  },
  linkButton: { alignSelf: 'center', padding: 10, marginTop: 4 },
  linkText: { color: '#1d4ed8', fontSize: 14, fontWeight: '600' },
});
