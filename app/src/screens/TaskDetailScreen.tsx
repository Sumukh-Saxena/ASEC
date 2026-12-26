import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { newIdempotencyKey } from '../api/client';
import { Person, TaskItem, TaskScope } from '../api/contract';
import { ApiError, isApiError } from '../api/errors';
import { Button } from '../components/Button';
import { CoordinationApi } from '../coordination/coordinationApi';
import { allowedTaskActions, TasksApi } from '../tasks/tasksApi';
import { DeclineTaskPanel } from './DeclineTaskPanel';
import { EscalationPanel } from './EscalationPanel';
import { CONFLICT_REFRESHED_MESSAGE, messageForApiError } from './messages';
import { ScreenState } from './ScreenState';
import { TaskDelegationPanel } from './TaskDelegationPanel';

export interface TaskDetailScreenProps {
  taskId: number;
  api: TasksApi;
  getToken: () => Promise<string | null>;
  me?: Person | null;
  coordinationApi?: CoordinationApi;
  onDone?: () => void;
  scope?: TaskScope;
}

type ActionKind = 'accept' | 'deny' | 'claim' | 'start' | 'complete';

export function TaskDetailScreen({
  taskId,
  api,
  getToken,
  me = null,
  coordinationApi,
  onDone,
  scope,
}: TaskDetailScreenProps) {
  const [task, setTask] = useState<TaskItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmingDeny, setConfirmingDeny] = useState(false);
  const inFlightRef = useRef(false);
  const pendingKeyRef = useRef<{ action: ActionKind; key: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const res = scope ? await api.get(token, taskId, scope) : await api.get(token, taskId);
      setTask(res.task);
    } catch (error) {
      setLoadError(error);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, taskId, scope]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  const runAction = async (action: ActionKind) => {
    if (inFlightRef.current) {
      return;
    }
    inFlightRef.current = true;
    setBusy(true);
    setActionMessage(null);

    if (pendingKeyRef.current?.action !== action) {
      pendingKeyRef.current = { action, key: newIdempotencyKey() };
    }
    const idempotencyKey = pendingKeyRef.current.key;

    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      if (action === 'accept') {
        await api.setAgreement(token, taskId, 'ACCEPTED', idempotencyKey);
      } else if (action === 'deny') {
        await api.setAgreement(token, taskId, 'DENIED', idempotencyKey);
      } else if (action === 'claim') {
        await api.claim(token, taskId, idempotencyKey);
      } else if (action === 'start') {
        await api.updateStatus(token, taskId, 'IN_PROGRESS', idempotencyKey);
      } else {
        await api.updateStatus(token, taskId, 'COMPLETED', idempotencyKey);
      }
      pendingKeyRef.current = null;
      setConfirmingDeny(false);

      try {
        const refreshed = scope ? await api.get(token, taskId, scope) : await api.get(token, taskId);
        setTask(refreshed.task);
      } catch (refreshError) {
        if (
          action === 'deny' &&
          isApiError(refreshError) &&
          refreshError.kind === 'not_found'
        ) {
          onDone?.();
          return;
        }
        throw refreshError;
      }
    } catch (error) {
      if (isApiError(error) && error.kind === 'conflict') {
        pendingKeyRef.current = null;
        setConfirmingDeny(false);
        setActionMessage(CONFLICT_REFRESHED_MESSAGE);
        await load();
      } else {
        setActionMessage(messageForApiError(error));
      }
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  };

  if (loading && !task) {
    return <ScreenState status="loading" />;
  }

  if (loadError && !task) {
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

  if (!task) {
    return <ScreenState status="empty" emptyMessage="Task not found." />;
  }

  const actions = allowedTaskActions(task);
  const neededLabel = task.people_needed_unlimited
    ? 'Unlimited'
    : task.people_needed === null
      ? 'Unspecified'
      : String(task.people_needed);

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.description}>{task.description}</Text>

      <View style={styles.card}>
        {task.assignment_mode !== 'EXPLICIT' ? (
          <>
            <Text style={styles.label}>Accepted / Needed</Text>
            <Text style={styles.value}>
              {task.accepted_count} / {neededLabel}
            </Text>
          </>
        ) : null}

        <Text style={styles.label}>Completed</Text>
        <Text style={styles.value}>{task.completed_count}</Text>

        <Text style={styles.label}>My Assignment</Text>
        <Text style={styles.value}>
          {task.my_assignment
            ? `${task.my_assignment.agreement} · ${task.my_assignment.work_status}`
            : 'Not assigned'}
        </Text>
        {task.assignment_mode === 'EXPLICIT' && task.my_assignment?.assigned_by ? (
          <>
            <Text style={styles.label}>ASSIGNED BY</Text>
            <Text style={styles.value}>
              {task.my_assignment.assigned_by.name}, {task.my_assignment.assigned_by.role}
            </Text>
          </>
        ) : null}
      </View>

      {actionMessage ? (
        <Text style={styles.banner}>{actionMessage}</Text>
      ) : null}

      <EscalationPanel
        me={me}
        coordinationApi={coordinationApi}
        itemType="TASK"
        itemId={task.id}
        crossVertical={
          task.task_type === 'CROSS_VERTICAL' &&
          task.source_vertical_id !== task.responsible_vertical_id
        }
        live={
          task.cancellation === 'ACTIVE' &&
          !(task.accepted_count > 0 && task.completed_count >= task.accepted_count)
        }
        escalation={task.escalation}
        getToken={getToken}
        onChanged={load}
      />

      <DeclineTaskPanel
        me={me}
        task={task}
        api={api}
        getToken={getToken}
        onDeclined={onDone ?? (() => load())}
        onReload={load}
      />

      <View style={styles.buttons}>
        {actions.canAccept ? (
          <Button
            testID="task-action-accept"
            label="Accept"
            loading={busy}
            onPress={() => {
              runAction('accept').catch(() => undefined);
            }}
          />
        ) : null}

        {actions.canDeny && !confirmingDeny ? (
          <Button
            label="Deny"
            variant="destructive"
            disabled={busy}
            onPress={() => setConfirmingDeny(true)}
          />
        ) : null}

        {actions.canDeny && confirmingDeny ? (
          <View style={styles.confirmBox}>
            <Text style={styles.confirmText}>
              Are you sure you want to deny this task?
            </Text>
            <View style={styles.confirmRow}>
              <Button
                label="Confirm deny"
                variant="destructive"
                disabled={busy}
                onPress={() => {
                  runAction('deny').catch(() => undefined);
                }}
              />
              <Button
                label="Keep task"
                variant="secondary"
                disabled={busy}
                onPress={() => setConfirmingDeny(false)}
              />
            </View>
          </View>
        ) : null}

        {actions.canClaim && (me === null || me.role.trim().toLowerCase() === 'volunteer') ? (
          <Button
            label="Claim"
            disabled={busy}
            onPress={() => {
              runAction('claim').catch(() => undefined);
            }}
          />
        ) : null}

        {actions.canStart ? (
          <Button
            label="Start"
            disabled={busy}
            onPress={() => {
              runAction('start').catch(() => undefined);
            }}
          />
        ) : null}

        {actions.canComplete ? (
          <Button
            label="Complete"
            disabled={busy}
            onPress={() => {
              runAction('complete').catch(() => undefined);
            }}
          />
        ) : null}
      </View>
      {me && api.delegations ? <TaskDelegationPanel task={task} me={me} api={api.delegations} getToken={getToken} /> : null}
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
    marginBottom: 16,
  },
  card: {
    backgroundColor: '#f9fafb',
    borderRadius: 8,
    padding: 16,
    marginBottom: 16,
  },
  label: {
    fontSize: 12,
    fontWeight: '600',
    color: '#6b7280',
    textTransform: 'uppercase',
    marginTop: 8,
  },
  value: {
    fontSize: 16,
    color: '#111827',
    marginTop: 2,
  },
  banner: {
    backgroundColor: '#fef3c7',
    color: '#92400e',
    padding: 12,
    borderRadius: 8,
    marginBottom: 16,
    fontSize: 14,
  },
  buttons: {
    gap: 12,
  },
  confirmBox: {
    backgroundColor: '#fef2f2',
    borderRadius: 8,
    padding: 12,
    gap: 10,
  },
  confirmText: {
    fontSize: 14,
    color: '#991b1b',
  },
  confirmRow: {
    flexDirection: 'row',
    gap: 10,
  },
});
