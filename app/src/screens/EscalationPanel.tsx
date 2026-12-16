import React, { useRef, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { newIdempotencyKey } from '../api/client';
import {
  CoordinationItemType,
  EscalationSummary,
  EscalationRaiseRequest,
  Person,
} from '../api/contract';
import { ApiError, isApiError } from '../api/errors';
import { CoordinationApi } from '../coordination/coordinationApi';
import {
  ESCALATION_CONFLICT_MESSAGE,
  ESCALATION_REASON_TOO_LONG,
  messageForApiError,
} from './messages';

const MAX_REASON_LENGTH = 1000;

export interface EscalationPanelProps {
  me?: Person | null;
  coordinationApi?: CoordinationApi;
  itemType: CoordinationItemType;
  itemId: number;
  crossVertical: boolean;
  live: boolean;
  escalation?: EscalationSummary | null;
  getToken: () => Promise<string | null>;
  onChanged: () => Promise<void> | void;
}

/**
 * Head/AH "Escalate to FCO" control and escalation status display.
 *
 * Eligibility is computed from the backend read model; the backend re-checks
 * role, involvement, item state and one-escalation-per-task on submit.
 */
export function EscalationPanel({
  me,
  coordinationApi,
  itemType,
  itemId,
  crossVertical,
  live,
  escalation,
  getToken,
  onChanged,
}: EscalationPanelProps) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlightRef = useRef(false);
  const keyRef = useRef<{ signature: string; key: string } | null>(null);

  const role = (me?.role ?? '').trim().toLowerCase();
  const canRaise =
    coordinationApi !== undefined &&
    (role === 'head' || role === 'ah') &&
    crossVertical &&
    live &&
    !escalation;

  const submit = async () => {
    if (inFlightRef.current || !coordinationApi) {
      return;
    }
    const trimmed = reason.trim();
    if (trimmed.length > MAX_REASON_LENGTH) {
      setError(ESCALATION_REASON_TOO_LONG);
      return;
    }
    inFlightRef.current = true;
    setBusy(true);
    setError(null);
    const body: EscalationRaiseRequest = {
      item_type: itemType,
      item_id: itemId,
      ...(trimmed ? { reason: trimmed } : {}),
    };
    const signature = JSON.stringify(body);
    if (keyRef.current?.signature !== signature) {
      keyRef.current = { signature, key: newIdempotencyKey() };
    }
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      await coordinationApi.raiseEscalation(
        token,
        body,
        keyRef.current.key,
      );
      keyRef.current = null;
      setOpen(false);
      setReason('');
      await onChanged();
    } catch (cause) {
      if (
        isApiError(cause) &&
        cause.kind !== 'network' &&
        cause.kind !== 'timeout'
      ) {
        keyRef.current = null;
      }
      if (isApiError(cause) && cause.kind === 'conflict') {
        setError(ESCALATION_CONFLICT_MESSAGE);
        setOpen(false);
        await onChanged();
      } else {
        setError(messageForApiError(cause));
      }
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  };

  if (!escalation && !canRaise && error === null) {
    return null;
  }

  return (
    <View style={styles.container}>
      {escalation ? (
        <Text testID="escalation-status" style={styles.status}>
          Escalated to FCO: {escalation.status}
        </Text>
      ) : null}

      {error ? (
        <Text testID="escalate-error" style={styles.error}>
          {error}
        </Text>
      ) : null}

      {canRaise && !open ? (
        <Pressable
          testID="escalate-open"
          accessibilityRole="button"
          disabled={busy}
          onPress={() => {
            setError(null);
            setOpen(true);
          }}
          style={styles.secondaryButton}
        >
          <Text style={styles.secondaryText}>Escalate to FCO</Text>
        </Pressable>
      ) : null}

      {canRaise && open ? (
        <View style={styles.form}>
          <Text style={styles.label}>Reason (optional)</Text>
          <TextInput
            testID="escalate-reason"
            accessibilityLabel="Escalation reason"
            value={reason}
            onChangeText={setReason}
            maxLength={MAX_REASON_LENGTH}
            multiline
            style={styles.input}
          />
          <Text style={styles.counter}>
            {reason.trim().length}/{MAX_REASON_LENGTH}
          </Text>
          <Pressable
            testID="escalate-submit"
            accessibilityRole="button"
            disabled={busy}
            onPress={() => {
              submit().catch(() => undefined);
            }}
            style={[styles.primaryButton, busy ? styles.disabled : null]}
          >
            {busy ? (
              <ActivityIndicator color="#ffffff" />
            ) : (
              <Text style={styles.primaryText}>Submit escalation</Text>
            )}
          </Pressable>
          <Pressable
            testID="escalate-cancel"
            accessibilityRole="button"
            disabled={busy}
            onPress={() => {
              setOpen(false);
              setError(null);
            }}
            style={styles.cancelButton}
          >
            <Text style={styles.cancelText}>Cancel</Text>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: '#f9fafb',
    borderRadius: 8,
    padding: 12,
    marginBottom: 16,
    gap: 8,
  },
  status: {
    color: '#1d4ed8',
    fontSize: 14,
    fontWeight: '700',
  },
  label: {
    color: '#374151',
    fontSize: 13,
    fontWeight: '600',
  },
  input: {
    borderWidth: 1,
    borderColor: '#d1d5db',
    borderRadius: 8,
    padding: 10,
    backgroundColor: '#ffffff',
    minHeight: 72,
    fontSize: 15,
  },
  counter: {
    color: '#6b7280',
    fontSize: 12,
    alignSelf: 'flex-end',
  },
  form: {
    gap: 8,
  },
  primaryButton: {
    backgroundColor: '#1d4ed8',
    borderRadius: 8,
    paddingVertical: 12,
    alignItems: 'center',
  },
  primaryText: {
    color: '#ffffff',
    fontWeight: '700',
  },
  secondaryButton: {
    backgroundColor: '#e5e7eb',
    borderRadius: 8,
    paddingVertical: 12,
    alignItems: 'center',
  },
  secondaryText: {
    color: '#111827',
    fontWeight: '700',
  },
  cancelButton: {
    paddingVertical: 8,
    alignItems: 'center',
  },
  cancelText: {
    color: '#374151',
    fontWeight: '600',
  },
  disabled: {
    opacity: 0.55,
  },
  error: {
    color: '#b91c1c',
  },
});
