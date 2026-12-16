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
import { DeclineTaskRequest, Person, TaskItem } from '../api/contract';
import { ApiError, isApiError } from '../api/errors';
import { canDeclineHeadTask, TasksApi } from '../tasks/tasksApi';
import {
  DECLINE_CONFLICT_MESSAGE,
  DECLINE_HELP_TEXT,
  DECLINE_REASON_REQUIRED,
  ESCALATION_REASON_TOO_LONG,
  messageForApiError,
} from './messages';

const MAX_REASON_LENGTH = 1000;

export interface DeclineTaskPanelProps {
  me?: Person | null;
  task: TaskItem;
  api: TasksApi;
  getToken: () => Promise<string | null>;
  /** Called after a successful decline. */
  onDeclined: () => Promise<void> | void;
  /** Called after a conflict so the screen can reload the latest state. */
  onReload?: () => Promise<void> | void;
}

/**
 * Head-of-responsible-vertical "Decline task" control for a live, Head-created
 * cross-vertical task while no assignee has accepted work.
 *
 * Eligibility is computed from the backend read model; the backend re-checks
 * role, involvement, task state and the creator's role on submit.
 */
export function DeclineTaskPanel({
  me,
  task,
  api,
  getToken,
  onDeclined,
  onReload,
}: DeclineTaskPanelProps) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlightRef = useRef(false);
  const keyRef = useRef<{ signature: string; key: string } | null>(null);

  const canDecline = canDeclineHeadTask(me ?? null, task);

  const submit = async () => {
    if (inFlightRef.current) {
      return;
    }
    const trimmed = reason.trim();
    if (!trimmed) {
      setError(DECLINE_REASON_REQUIRED);
      return;
    }
    if (trimmed.length > MAX_REASON_LENGTH) {
      setError(ESCALATION_REASON_TOO_LONG);
      return;
    }
    inFlightRef.current = true;
    setBusy(true);
    setError(null);
    const body: DeclineTaskRequest = { reason: trimmed };
    const signature = JSON.stringify({ taskId: task.id, body });
    if (keyRef.current?.signature !== signature) {
      keyRef.current = { signature, key: newIdempotencyKey() };
    }
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      await api.decline(token, task.id, body, keyRef.current.key);
      keyRef.current = null;
      setOpen(false);
      setReason('');
      await onDeclined();
    } catch (cause) {
      if (
        isApiError(cause) &&
        cause.kind !== 'network' &&
        cause.kind !== 'timeout'
      ) {
        // A request the server answered must not be replayed with the same key.
        keyRef.current = null;
      }
      if (isApiError(cause) && cause.kind === 'conflict') {
        setError(DECLINE_CONFLICT_MESSAGE);
        setOpen(false);
        await (onReload ?? onDeclined)();
      } else {
        setError(messageForApiError(cause));
      }
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  };

  if (!canDecline && error === null) {
    return null;
  }

  return (
    <View style={styles.container}>
      {error ? (
        <Text testID="decline-task-error" style={styles.error}>
          {error}
        </Text>
      ) : null}

      {canDecline && !open ? (
        <>
          <Text style={styles.help}>{DECLINE_HELP_TEXT}</Text>
          <Pressable
            testID="decline-task-open"
            accessibilityRole="button"
            disabled={busy}
            onPress={() => {
              setError(null);
              setOpen(true);
            }}
            style={styles.secondaryButton}
          >
            <Text style={styles.secondaryText}>Decline task</Text>
          </Pressable>
        </>
      ) : null}

      {canDecline && open ? (
        <View style={styles.form}>
          <Text style={styles.label}>Reason (required)</Text>
          <TextInput
            testID="decline-reason-input"
            accessibilityLabel="Decline reason"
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
            testID="decline-task-confirm"
            accessibilityRole="button"
            disabled={busy}
            onPress={() => {
              submit().catch(() => undefined);
            }}
            style={[styles.dangerButton, busy ? styles.disabled : null]}
          >
            {busy ? (
              <ActivityIndicator color="#ffffff" />
            ) : (
              <Text style={styles.dangerText}>Decline and escalate</Text>
            )}
          </Pressable>
          <Pressable
            testID="decline-task-keep"
            accessibilityRole="button"
            disabled={busy}
            onPress={() => {
              setOpen(false);
              setError(null);
            }}
            style={styles.cancelButton}
          >
            <Text style={styles.cancelText}>Keep task</Text>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: '#fef2f2',
    borderRadius: 8,
    padding: 12,
    marginBottom: 16,
    gap: 8,
  },
  help: {
    color: '#7f1d1d',
    fontSize: 13,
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
  dangerButton: {
    backgroundColor: '#b91c1c',
    borderRadius: 8,
    paddingVertical: 12,
    alignItems: 'center',
  },
  dangerText: {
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
