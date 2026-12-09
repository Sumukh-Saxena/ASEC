import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { newIdempotencyKey } from '../api/client';
import { TaskProgress } from '../api/contract';
import { ApiError } from '../api/errors';
import { DashboardApi } from '../dashboard/dashboardApi';
import { TasksApi } from '../tasks/tasksApi';
import { messageForApiError } from './messages';
import { ScreenState } from './ScreenState';

export interface AhCreatedTaskDetailScreenProps {
  taskId: number;
  dashboardApi: DashboardApi;
  tasksApi: TasksApi;
  getToken: () => Promise<string | null>;
  onCancelled?: () => void;
}

export function AhCreatedTaskDetailScreen({
  taskId,
  dashboardApi,
  tasksApi,
  getToken,
  onCancelled,
}: AhCreatedTaskDetailScreenProps) {
  const [progress, setProgress] = useState<TaskProgress | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const [reason, setReason] = useState('');
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlightRef = useRef(false);
  const cancelKeyRef = useRef<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const res = await dashboardApi.ah(token);
      const found = res.created_tasks.find((item) => item.task.id === taskId) ?? null;
      setProgress(found);
    } catch (error) {
      setLoadError(error);
    } finally {
      setLoading(false);
    }
  }, [dashboardApi, getToken, taskId]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  const handleConfirmCancel = async () => {
    if (inFlightRef.current) {
      return;
    }
    const trimmed = reason.trim();
    if (!trimmed) {
      setActionError('Enter a cancellation reason.');
      return;
    }
    inFlightRef.current = true;
    setBusy(true);
    setActionError(null);
    if (!cancelKeyRef.current) {
      cancelKeyRef.current = newIdempotencyKey();
    }
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      await tasksApi.cancel(token, taskId, trimmed, cancelKeyRef.current);
      cancelKeyRef.current = null;
      onCancelled?.();
    } catch (error) {
      setActionError(messageForApiError(error));
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  };

  if (loading && !progress) {
    return <ScreenState status="loading" />;
  }

  if (loadError && !progress) {
    return (
      <ScreenState
        status="error"
        error={loadError}
        onRetry={() => {
          load().catch(() => undefined);
        }}
      />
    );
  }

  if (!progress) {
    return <ScreenState status="empty" emptyMessage="Task not found." />;
  }

  const { task, assignees } = progress;

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.description}>{task.description}</Text>
      <Text style={styles.summary}>
        Accepted {task.accepted_count} · Completed {task.completed_count} ·{' '}
        {task.cancellation}
      </Text>

      <Text style={styles.sectionTitle}>Assignees</Text>
      {assignees.length === 0 ? (
        <Text style={styles.emptyAssignees}>No assignees yet.</Text>
      ) : (
        assignees.map((assignee) => (
          <View key={assignee.person.id} style={styles.assigneeRow}>
            <Text style={styles.assigneeName}>{assignee.person.name}</Text>
            <Text style={styles.assigneeStatus}>
              {assignee.agreement} · {assignee.work_status}
              {assignee.cancelled ? ' (Cancelled)' : ''}
            </Text>
          </View>
        ))
      )}

      {actionError ? <Text style={styles.errorText}>{actionError}</Text> : null}

      {task.cancellation === 'ACTIVE' && !confirmingCancel ? (
        <Pressable
          accessibilityRole="button"
          disabled={busy}
          onPress={() => setConfirmingCancel(true)}
          style={styles.dangerButton}
        >
          <Text style={styles.buttonText}>Cancel task</Text>
        </Pressable>
      ) : null}

      {task.cancellation === 'ACTIVE' && confirmingCancel ? (
        <View style={styles.confirmBox}>
          <Text style={styles.confirmTitle}>Cancel this task?</Text>
          <TextInput
            testID="cancel-reason-input"
            value={reason}
            onChangeText={setReason}
            placeholder="Reason for cancellation"
            style={styles.input}
          />
          <View style={styles.confirmRow}>
            <Pressable
              accessibilityRole="button"
              disabled={busy}
              onPress={() => {
                handleConfirmCancel().catch(() => undefined);
              }}
              style={[styles.dangerButton, busy ? styles.disabled : null]}
            >
              <Text style={styles.buttonText}>Confirm cancel</Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              disabled={busy}
              onPress={() => setConfirmingCancel(false)}
              style={styles.secondaryButton}
            >
              <Text style={styles.secondaryButtonText}>Keep task</Text>
            </Pressable>
          </View>
        </View>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    padding: 20,
    backgroundColor: '#ffffff',
    flexGrow: 1,
  },
  description: {
    fontSize: 22,
    fontWeight: '700',
    color: '#111827',
    marginBottom: 8,
  },
  summary: {
    fontSize: 14,
    color: '#4b5563',
    marginBottom: 20,
  },
  sectionTitle: {
    fontSize: 14,
    fontWeight: '700',
    color: '#374151',
    textTransform: 'uppercase',
    marginBottom: 10,
  },
  emptyAssignees: {
    fontSize: 14,
    color: '#6b7280',
    marginBottom: 16,
  },
  assigneeRow: {
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: '#e5e7eb',
  },
  assigneeName: {
    fontSize: 16,
    fontWeight: '600',
    color: '#111827',
  },
  assigneeStatus: {
    fontSize: 13,
    color: '#4b5563',
    marginTop: 2,
  },
  errorText: {
    color: '#b91c1c',
    marginTop: 12,
    fontSize: 14,
  },
  dangerButton: {
    backgroundColor: '#b91c1c',
    borderRadius: 8,
    paddingVertical: 12,
    paddingHorizontal: 16,
    alignItems: 'center',
    marginTop: 20,
  },
  secondaryButton: {
    backgroundColor: '#e5e7eb',
    borderRadius: 8,
    paddingVertical: 12,
    paddingHorizontal: 16,
    alignItems: 'center',
    marginTop: 20,
  },
  disabled: {
    opacity: 0.5,
  },
  buttonText: {
    color: '#ffffff',
    fontSize: 16,
    fontWeight: '600',
  },
  secondaryButtonText: {
    color: '#111827',
    fontSize: 16,
    fontWeight: '600',
  },
  confirmBox: {
    backgroundColor: '#fef2f2',
    borderRadius: 8,
    padding: 12,
    marginTop: 16,
  },
  confirmTitle: {
    fontSize: 14,
    fontWeight: '600',
    color: '#991b1b',
    marginBottom: 8,
  },
  input: {
    borderWidth: 1,
    borderColor: '#fca5a5',
    borderRadius: 8,
    padding: 10,
    backgroundColor: '#ffffff',
    fontSize: 15,
  },
  confirmRow: {
    flexDirection: 'row',
    gap: 10,
  },
});
