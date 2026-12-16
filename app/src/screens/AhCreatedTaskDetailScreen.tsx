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
import { Person, TaskEditRequest, TaskProgress } from '../api/contract';
import { ApiError, isApiError } from '../api/errors';
import { CoordinationApi } from '../coordination/coordinationApi';
import { DashboardApi } from '../dashboard/dashboardApi';
import { canManageTask, TasksApi } from '../tasks/tasksApi';
import { DeclineTaskPanel } from './DeclineTaskPanel';
import { EscalationPanel } from './EscalationPanel';
import {
  DISCARD_EDIT_CONFIRM,
  EMPTY_TASK_DESCRIPTION_MESSAGE,
  INVALID_PEOPLE_MESSAGE,
  messageForApiError,
  REASSIGN_CHOOSE_ADD,
  REASSIGN_CHOOSE_REMOVE,
  STALE_EDIT_MESSAGE,
} from './messages';
import { ScreenState } from './ScreenState';

export interface AhCreatedTaskDetailScreenProps {
  taskId: number;
  dashboardApi: DashboardApi;
  tasksApi: TasksApi;
  getToken: () => Promise<string | null>;
  /** The signed-in person; only used to decide which controls are offered. */
  me?: Person | null;
  coordinationApi?: CoordinationApi;
  onCancelled?: () => void;
}

export function AhCreatedTaskDetailScreen({
  taskId,
  dashboardApi,
  tasksApi,
  getToken,
  me = null,
  coordinationApi,
  onCancelled,
}: AhCreatedTaskDetailScreenProps) {
  const [progress, setProgress] = useState<TaskProgress | null>(null);
  const [volunteers, setVolunteers] = useState<Person[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<unknown>(null);

  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const [reason, setReason] = useState('');
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlightRef = useRef(false);
  const cancelKeyRef = useRef<string | null>(null);

  const [editing, setEditing] = useState(false);
  const [draftDescription, setDraftDescription] = useState('');
  const [draftPeople, setDraftPeople] = useState('');
  const [editError, setEditError] = useState<string | null>(null);
  const [staleEdit, setStaleEdit] = useState(false);
  const [confirmingDiscard, setConfirmingDiscard] = useState(false);
  const [editBusy, setEditBusy] = useState(false);
  const editInFlightRef = useRef(false);
  const editKeyRef = useRef<string | null>(null);

  const [reassigning, setReassigning] = useState(false);
  const [removeId, setRemoveId] = useState<number | null>(null);
  const [addId, setAddId] = useState<number | null>(null);
  const [reassignError, setReassignError] = useState<string | null>(null);
  const [reassignBusy, setReassignBusy] = useState(false);
  const reassignInFlightRef = useRef(false);
  const reassignKeyRef = useRef<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      if (me?.role.trim().toLowerCase() === 'head') {
        const res = await dashboardApi.head(token);
        const found = res.tasks.find((item) => item.task.id === taskId) ?? null;
        setProgress(found);
        setVolunteers(
          res.people.filter((person) => person.role.trim().toLowerCase() === 'volunteer'),
        );
      } else {
        const res = await dashboardApi.ah(token);
        const found = res.created_tasks.find((item) => item.task.id === taskId) ?? null;
        setProgress(found);
        setVolunteers(res.volunteers);
      }
    } catch (error) {
      setLoadError(error);
    } finally {
      setLoading(false);
    }
  }, [dashboardApi, getToken, taskId, me]);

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

  const openEdit = () => {
    const current = progress;
    if (!current) {
      return;
    }
    setDraftDescription(current.task.description);
    setDraftPeople(
      current.task.people_needed === null
        ? ''
        : String(current.task.people_needed),
    );
    setEditError(null);
    setStaleEdit(false);
    setConfirmingDiscard(false);
    editKeyRef.current = null;
    setEditing(true);
  };

  const closeEdit = () => {
    setEditing(false);
    setConfirmingDiscard(false);
    setEditError(null);
    setStaleEdit(false);
    editKeyRef.current = null;
  };

  const handleEditFailure = (error: unknown) => {
    if (isApiError(error) && error.kind !== 'network' && error.kind !== 'timeout') {
      // A request the server answered must not be replayed with the same key.
      editKeyRef.current = null;
    }
    if (isApiError(error) && error.kind === 'conflict') {
      setStaleEdit(true);
      setEditError(STALE_EDIT_MESSAGE);
      return;
    }
    setEditError(messageForApiError(error));
  };

  const applyEditResult = (task: TaskProgress['task']) => {
    setProgress((current) =>
      current === null ? current : { ...current, task },
    );
    closeEdit();
  };

  const buildEditBody = (
    current: TaskProgress,
    version: number,
  ): TaskEditRequest => {
    const body: TaskEditRequest = { expected_version: version };
    const trimmed = draftDescription.trim();
    if (trimmed !== current.task.description) {
      body.description = trimmed;
    }
    const loadedPeople =
      current.task.people_needed === null
        ? ''
        : String(current.task.people_needed);
    if (draftPeople !== loadedPeople) {
      body.people_needed = Number(draftPeople);
    }
    return body;
  };

  const validateDraft = (current: TaskProgress): TaskEditRequest | null => {
    if (draftDescription.trim() === '') {
      setEditError(EMPTY_TASK_DESCRIPTION_MESSAGE);
      return null;
    }
    const loadedPeople =
      current.task.people_needed === null
        ? ''
        : String(current.task.people_needed);
    if (draftPeople !== loadedPeople) {
      const parsed = Number(draftPeople);
      if (!Number.isInteger(parsed) || parsed < 1) {
        setEditError(INVALID_PEOPLE_MESSAGE);
        return null;
      }
    }
    return buildEditBody(current, current.task.version);
  };

  const handleSaveEdit = async () => {
    if (editInFlightRef.current || !progress) {
      return;
    }
    const body = validateDraft(progress);
    if (body === null) {
      return;
    }
    if (body.description === undefined && body.people_needed === undefined) {
      closeEdit();
      return;
    }
    editInFlightRef.current = true;
    setEditBusy(true);
    setEditError(null);
    setStaleEdit(false);
    setConfirmingDiscard(false);
    if (!editKeyRef.current) {
      editKeyRef.current = newIdempotencyKey();
    }
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const res = await tasksApi.edit(token, taskId, body, editKeyRef.current);
      editKeyRef.current = null;
      applyEditResult(res.task);
    } catch (error) {
      handleEditFailure(error);
    } finally {
      editInFlightRef.current = false;
      setEditBusy(false);
    }
  };

  const handleReload = async () => {
    if (editInFlightRef.current) {
      return;
    }
    editInFlightRef.current = true;
    setEditBusy(true);
    setEditError(null);
    setStaleEdit(false);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const latest = await tasksApi.get(token, taskId);
      setProgress((current) =>
        current === null ? current : { ...current, task: latest.task },
      );
      setDraftDescription(latest.task.description);
      setDraftPeople(
        latest.task.people_needed === null
          ? ''
          : String(latest.task.people_needed),
      );
      editKeyRef.current = null;
    } catch (error) {
      handleEditFailure(error);
    } finally {
      editInFlightRef.current = false;
      setEditBusy(false);
    }
  };

  const handleApplyAgain = async () => {
    if (editInFlightRef.current || !progress) {
      return;
    }
    const body = validateDraft(progress);
    if (body === null) {
      return;
    }
    editInFlightRef.current = true;
    setEditBusy(true);
    setEditError(null);
    setStaleEdit(false);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const latest = await tasksApi.get(token, taskId);
      setProgress((current) =>
        current === null ? current : { ...current, task: latest.task },
      );
      editKeyRef.current = newIdempotencyKey();
      const latestBody: TaskEditRequest = {
        ...body,
        expected_version: latest.task.version,
      };
      const res = await tasksApi.edit(
        token,
        taskId,
        latestBody,
        editKeyRef.current,
      );
      editKeyRef.current = null;
      applyEditResult(res.task);
    } catch (error) {
      handleEditFailure(error);
    } finally {
      editInFlightRef.current = false;
      setEditBusy(false);
    }
  };

  const openReassign = () => {
    setRemoveId(null);
    setAddId(null);
    setReassignError(null);
    reassignKeyRef.current = null;
    setReassigning(true);
  };

  const closeReassign = () => {
    setReassigning(false);
    setRemoveId(null);
    setAddId(null);
    setReassignError(null);
    reassignKeyRef.current = null;
  };

  const handleReassign = async () => {
    if (reassignInFlightRef.current || !progress) {
      return;
    }
    if (removeId === null || addId === null) {
      return;
    }
    reassignInFlightRef.current = true;
    setReassignBusy(true);
    setReassignError(null);
    if (!reassignKeyRef.current) {
      reassignKeyRef.current = newIdempotencyKey();
    }
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      await tasksApi.reassign(
        token,
        taskId,
        {
          expected_version: progress.task.version,
          add: [addId],
          remove: [removeId],
        },
        reassignKeyRef.current,
      );
      reassignKeyRef.current = null;
      closeReassign();
      await load();
    } catch (error) {
      if (
        isApiError(error) &&
        error.kind !== 'network' &&
        error.kind !== 'timeout'
      ) {
        reassignKeyRef.current = null;
      }
      setReassignError(messageForApiError(error));
    } finally {
      reassignInFlightRef.current = false;
      setReassignBusy(false);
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
  const canManage = canManageTask(me, task);
  const activeAssignees = assignees.filter((assignee) => !assignee.cancelled);
  const loadedPeople =
    task.people_needed === null ? '' : String(task.people_needed);
  const dirty =
    draftDescription !== task.description || draftPeople !== loadedPeople;
  const reassignHint =
    removeId === null
      ? REASSIGN_CHOOSE_REMOVE
      : addId === null
        ? REASSIGN_CHOOSE_ADD
        : null;

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.description}>{task.description}</Text>
      <Text style={styles.summary}>
        Accepted {task.accepted_count} · Completed {task.completed_count} ·{' '}
        {task.cancellation}
      </Text>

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
        api={tasksApi}
        getToken={getToken}
        onDeclined={onCancelled ?? load}
        onReload={load}
      />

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

      {canManage && !editing && !reassigning ? (
        <View style={styles.actionRow}>
          <Pressable
            accessibilityRole="button"
            testID="edit-task-open"
            onPress={openEdit}
            style={styles.secondaryButton}
          >
            <Text style={styles.secondaryButtonText}>Edit task</Text>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            testID="reassign-open"
            onPress={openReassign}
            style={styles.secondaryButton}
          >
            <Text style={styles.secondaryButtonText}>Reassign</Text>
          </Pressable>
        </View>
      ) : null}

      {canManage && editing ? (
        <View style={styles.editBox}>
          <Text style={styles.confirmTitle}>Edit task</Text>
          <TextInput
            testID="edit-task-description"
            value={draftDescription}
            onChangeText={setDraftDescription}
            placeholder="Task description"
            style={styles.input}
          />
          {task.assignment_mode === 'OPEN' && !task.people_needed_unlimited ? (
            <TextInput
              testID="edit-task-people-needed"
              value={draftPeople}
              onChangeText={setDraftPeople}
              placeholder="People needed"
              keyboardType="number-pad"
              style={styles.input}
            />
          ) : null}

          {editError ? <Text style={styles.errorText}>{editError}</Text> : null}

          {staleEdit ? (
            <View style={styles.actionRow}>
              <Pressable
                accessibilityRole="button"
                testID="edit-task-reload"
                onPress={() => {
                  handleReload().catch(() => undefined);
                }}
                style={styles.secondaryButton}
              >
                <Text style={styles.secondaryButtonText}>Reload</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                testID="edit-task-apply-again"
                disabled={editBusy}
                onPress={() => {
                  handleApplyAgain().catch(() => undefined);
                }}
                style={[styles.primaryButton, editBusy ? styles.disabled : null]}
              >
                <Text style={styles.buttonText}>Apply my changes again</Text>
              </Pressable>
            </View>
          ) : null}

          <View style={styles.actionRow}>
            <Pressable
              accessibilityRole="button"
              testID="edit-task-save"
              disabled={editBusy}
              onPress={() => {
                handleSaveEdit().catch(() => undefined);
              }}
              style={[styles.primaryButton, editBusy ? styles.disabled : null]}
            >
              <Text style={styles.buttonText}>
                {editBusy ? 'Saving...' : 'Save'}
              </Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              testID="edit-task-discard"
              disabled={editBusy}
              onPress={() => {
                if (dirty) {
                  setConfirmingDiscard(true);
                } else {
                  closeEdit();
                }
              }}
              style={styles.secondaryButton}
            >
              <Text style={styles.secondaryButtonText}>Discard</Text>
            </Pressable>
          </View>

          {confirmingDiscard ? (
            <View style={styles.confirmBox}>
              <Text style={styles.confirmTitle}>{DISCARD_EDIT_CONFIRM}</Text>
              <Pressable
                accessibilityRole="button"
                testID="edit-task-discard-confirm"
                onPress={closeEdit}
                style={styles.dangerButton}
              >
                <Text style={styles.buttonText}>Discard changes</Text>
              </Pressable>
            </View>
          ) : null}
        </View>
      ) : null}

      {canManage && reassigning ? (
        <View style={styles.editBox}>
          <Text style={styles.confirmTitle}>Reassign</Text>
          <Text style={styles.sectionTitle}>Person to replace</Text>
          {activeAssignees.length === 0 ? (
            <Text style={styles.emptyAssignees}>No active assignees.</Text>
          ) : (
            activeAssignees.map((assignee) => (
              <Pressable
                key={assignee.person.id}
                accessibilityRole="button"
                testID={`reassign-remove-${assignee.person.id}`}
                onPress={() => {
                  setRemoveId(assignee.person.id);
                  if (addId === assignee.person.id) {
                    setAddId(null);
                  }
                }}
                style={[
                  styles.choiceRow,
                  removeId === assignee.person.id ? styles.choiceSelected : null,
                ]}
              >
                <Text style={styles.choiceText}>{assignee.person.name}</Text>
              </Pressable>
            ))
          )}

          <Text style={styles.sectionTitle}>Replacement volunteer</Text>
          {volunteers.length === 0 ? (
            <Text style={styles.emptyAssignees}>No volunteers available.</Text>
          ) : (
            volunteers.map((volunteer) => (
              <Pressable
                key={volunteer.id}
                accessibilityRole="button"
                testID={`reassign-add-${volunteer.id}`}
                onPress={() => {
                  setAddId(volunteer.id);
                  if (removeId === volunteer.id) {
                    setRemoveId(null);
                  }
                }}
                style={[
                  styles.choiceRow,
                  addId === volunteer.id ? styles.choiceSelected : null,
                ]}
              >
                <Text style={styles.choiceText}>{volunteer.name}</Text>
              </Pressable>
            ))
          )}

          {reassignHint ? (
            <Text style={styles.hintText}>{reassignHint}</Text>
          ) : null}
          {reassignError ? (
            <Text style={styles.errorText}>{reassignError}</Text>
          ) : null}

          <View style={styles.actionRow}>
            <Pressable
              accessibilityRole="button"
              testID="reassign-confirm"
              disabled={reassignBusy}
              onPress={() => {
                handleReassign().catch(() => undefined);
              }}
              style={[styles.primaryButton, reassignBusy ? styles.disabled : null]}
            >
              <Text style={styles.buttonText}>
                {reassignBusy ? 'Reassigning...' : 'Reassign'}
              </Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              disabled={reassignBusy}
              onPress={closeReassign}
              style={styles.secondaryButton}
            >
              <Text style={styles.secondaryButtonText}>Close</Text>
            </Pressable>
          </View>
        </View>
      ) : null}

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
    marginTop: 12,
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
  hintText: {
    color: '#92400e',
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
  primaryButton: {
    backgroundColor: '#1d4ed8',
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
  actionRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 10,
  },
  choiceRow: {
    borderWidth: 1,
    borderColor: '#d1d5db',
    borderRadius: 8,
    paddingVertical: 10,
    paddingHorizontal: 12,
    marginBottom: 8,
    backgroundColor: '#ffffff',
  },
  choiceSelected: {
    borderColor: '#1d4ed8',
    backgroundColor: '#eff6ff',
  },
  choiceText: {
    fontSize: 15,
    color: '#111827',
  },
  editBox: {
    backgroundColor: '#f9fafb',
    borderRadius: 8,
    padding: 12,
    marginTop: 16,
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
    borderColor: '#d1d5db',
    borderRadius: 8,
    padding: 10,
    backgroundColor: '#ffffff',
    fontSize: 15,
    marginBottom: 8,
  },
  confirmRow: {
    flexDirection: 'row',
    gap: 10,
  },
});
