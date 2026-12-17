import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { newIdempotencyKey } from '../api/client';
import {
  AhSummary,
  CreateTaskRequest,
  HeadSummary,
  Person,
  VerticalSummary,
} from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { DashboardApi } from '../dashboard/dashboardApi';
import { TasksApi } from '../tasks/tasksApi';
import { spacing } from '../theme/tokens';
import { messageForApiError } from './messages';
import { ScreenState } from './ScreenState';

export interface CreateTaskScreenProps {
  me: Person;
  tasksApi: TasksApi;
  dashboardApi: DashboardApi;
  getToken: () => Promise<string | null>;
  onCreated: (taskId: number) => void;
}

export function CreateTaskScreen({
  me,
  tasksApi,
  dashboardApi,
  getToken,
  onCreated,
}: CreateTaskScreenProps) {
  const [volunteers, setVolunteers] = useState<Person[]>([]);
  const [ownAhs, setOwnAhs] = useState<Person[]>([]);
  const [verticalAhs, setVerticalAhs] = useState<AhSummary[]>([]);
  const [verticalHeads, setVerticalHeads] = useState<HeadSummary[]>([]);
  const [verticals, setVerticals] = useState<VerticalSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [ahLoading, setAhLoading] = useState(false);
  const [ahError, setAhError] = useState<string | null>(null);
  const [ahRetry, setAhRetry] = useState(0);

  const [verticalId, setVerticalId] = useState<number | null>(
    me.vertical_ids[0] ?? null,
  );
  const [mode, setMode] = useState<'EXPLICIT' | 'OPEN'>('EXPLICIT');
  const [taskType, setTaskType] = useState<'INTERNAL' | 'CROSS_VERTICAL'>(
    'INTERNAL',
  );
  const [responsibleVerticalId, setResponsibleVerticalId] =
    useState<number | null>(null);
  const [description, setDescription] = useState('');
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [peopleNeeded, setPeopleNeeded] = useState('1');
  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const inFlightRef = useRef(false);
  const pendingRef = useRef<{ signature: string; key: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const isHead = me.role.trim().toLowerCase() === 'head';
      const [res, verticalList] = await Promise.all([
        isHead ? dashboardApi.head(token) : dashboardApi.ah(token),
        dashboardApi.verticals(token),
      ]);
      if ('people' in res) {
        setOwnAhs(
          res.people.filter(
            (person) => person.role.trim().toLowerCase() === 'ah',
          ),
        );
        setVolunteers(
          res.people.filter(
            (person) => person.role.trim().toLowerCase() === 'volunteer',
          ),
        );
      } else {
        setOwnAhs([]);
        setVolunteers(res.volunteers);
      }
      setVerticals(verticalList.verticals);
      setResponsibleVerticalId(
        verticalList.verticals.find(
          (item) => item.id !== (me.vertical_ids[0] ?? null),
        )?.id ??
          null,
      );
    } catch (error) {
      setLoadError(error);
    } finally {
      setLoading(false);
    }
  }, [dashboardApi, getToken, me]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  useEffect(() => {
    if (taskType !== 'CROSS_VERTICAL' || responsibleVerticalId === null) {
      setVerticalAhs([]);
      setVerticalHeads([]);
      setAhError(null);
      setAhLoading(false);
      return;
    }
    let cancelled = false;
    const isHeadRole = me.role.trim().toLowerCase() === 'head';
    setAhLoading(true);
    setAhError(null);
    (async () => {
      try {
        const token = await getToken();
        if (!token) {
          throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
        }
        if (isHeadRole) {
          const response = await dashboardApi.heads(token, responsibleVerticalId);
          if (!cancelled) {
            setVerticalAhs([]);
            setVerticalHeads(response.heads);
          }
        } else {
          const response = await dashboardApi.ahs(token, responsibleVerticalId);
          if (!cancelled) {
            setVerticalHeads([]);
            setVerticalAhs(response.ahs);
          }
        }
      } catch (error) {
        if (!cancelled) {
          setVerticalAhs([]);
          setVerticalHeads([]);
          setAhError(messageForApiError(error));
        }
      } finally {
        if (!cancelled) {
          setAhLoading(false);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [dashboardApi, getToken, me.role, responsibleVerticalId, taskType, ahRetry]);

  const toggleVolunteer = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  const selectTaskType = (next: 'INTERNAL' | 'CROSS_VERTICAL') => {
    setTaskType(next);
    setSelectedIds([]);
    setValidationError(null);
    setSubmitError(null);
    if (next === 'CROSS_VERTICAL') {
      setMode('EXPLICIT');
    }
  };

  const selectVertical = (vid: number) => {
    setVerticalId(vid);
    setSelectedIds([]);
    if (responsibleVerticalId === vid) {
      setResponsibleVerticalId(
        verticals.find((item) => item.id !== vid)?.id ?? null,
      );
    }
  };

  const selectResponsibleVertical = (id: number) => {
    setResponsibleVerticalId(id);
    setSelectedIds([]);
  };

  const handleSubmit = async () => {
    if (inFlightRef.current) {
      return;
    }

    const isCrossVertical = taskType === 'CROSS_VERTICAL';
    const assignmentMode = isCrossVertical ? 'EXPLICIT' : mode;
    const trimmed = description.trim();
    if (!trimmed) {
      setValidationError('Enter a task description.');
      return;
    }
    if (verticalId === null) {
      setValidationError('Select a vertical.');
      return;
    }
    if (
      isCrossVertical &&
      (responsibleVerticalId === null || responsibleVerticalId === verticalId)
    ) {
      setValidationError('Select a different responsible vertical.');
      return;
    }
    if (assignmentMode === 'EXPLICIT' && selectedIds.length === 0) {
      const isHeadRole = me.role.trim().toLowerCase() === 'head';
      setValidationError(
        isCrossVertical
          ? isHeadRole
            ? 'Select at least one relevant Head.'
            : 'Select at least one responsible AH.'
          : isHeadRole
            ? 'Select at least one assignee.'
            : 'Select at least one volunteer.',
      );
      return;
    }

    let body: CreateTaskRequest;
    if (assignmentMode === 'EXPLICIT') {
      body = {
        source_vertical_id: verticalId,
        task_type: taskType,
        assignment_mode: 'EXPLICIT',
        description: trimmed,
        assignee_person_ids: [...selectedIds].sort((a, b) => a - b),
        ...(isCrossVertical
          ? { responsible_vertical_id: responsibleVerticalId ?? undefined }
          : {}),
      };
    } else {
      const needed = Number(peopleNeeded.trim());
      if (!Number.isInteger(needed) || needed < 1) {
        setValidationError('Enter a valid number of volunteers needed.');
        return;
      }
      body = {
        source_vertical_id: verticalId,
        task_type: taskType,
        assignment_mode: 'OPEN',
        description: trimmed,
        assignee_person_ids: [],
        people_needed: needed,
      };
    }

    setValidationError(null);
    setSubmitError(null);
    setSuccessMessage(null);
    inFlightRef.current = true;
    setSubmitting(true);

    const signature = JSON.stringify(body);
    if (pendingRef.current?.signature !== signature) {
      pendingRef.current = { signature, key: newIdempotencyKey() };
    }
    const idempotencyKey = pendingRef.current.key;

    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const res = await tasksApi.create(token, body, idempotencyKey);
      pendingRef.current = null;
      if (res.approval_state === 'PENDING') {
        setSuccessMessage('Sent for approval');
        return;
      }
      onCreated(res.task.id);
    } catch (error) {
      setSubmitError(messageForApiError(error));
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
    }
  };

  if (loading) {
    return <ScreenState status="loading" />;
  }

  if (loadError) {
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

  const isCrossVertical = taskType === 'CROSS_VERTICAL';
  const isHead = me.role.trim().toLowerCase() === 'head';
  const ownAhOptions = ownAhs.filter(
    (person) =>
      verticalId === null ||
      person.vertical_ids.length === 0 ||
      person.vertical_ids.includes(verticalId),
  );

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.label}>Vertical</Text>
      <View style={styles.chipRow}>
        {me.vertical_ids.map((vid) => {
          const selected = verticalId === vid;
          return (
            <Pressable
              key={vid}
              testID={`vertical-chip-${vid}`}
              accessibilityRole="button"
              onPress={() => selectVertical(vid)}
              style={[styles.chip, selected ? styles.chipSelected : null]}
            >
              <Text
                style={[styles.chipText, selected ? styles.chipTextSelected : null]}
              >
                Vertical {vid}
              </Text>
            </Pressable>
          );
        })}
      </View>

      <Text style={styles.label}>Task type</Text>
      <View style={styles.chipRow}>
        <Pressable
          testID="task-type-same-vertical"
          accessibilityRole="button"
          onPress={() => selectTaskType('INTERNAL')}
          style={[styles.chip, taskType === 'INTERNAL' ? styles.chipSelected : null]}
        >
          <Text style={[styles.chipText, taskType === 'INTERNAL' ? styles.chipTextSelected : null]}>
            Same vertical
          </Text>
        </Pressable>
        <Pressable
          testID="task-type-another-vertical"
          accessibilityRole="button"
          onPress={() => selectTaskType('CROSS_VERTICAL')}
          style={[styles.chip, taskType === 'CROSS_VERTICAL' ? styles.chipSelected : null]}
        >
          <Text style={[styles.chipText, taskType === 'CROSS_VERTICAL' ? styles.chipTextSelected : null]}>
            Another vertical
          </Text>
        </Pressable>
      </View>
      {isCrossVertical ? (
        <>
          <Text style={styles.label}>Responsible vertical</Text>
          <View style={styles.chipRow}>
            {verticals
              .filter((item) => item.id !== verticalId)
              .map((item) => {
                const selected = responsibleVerticalId === item.id;
                return (
                  <Pressable
                    key={item.id}
                    testID={`responsible-vertical-${item.id}`}
                    accessibilityRole="button"
                    onPress={() => selectResponsibleVertical(item.id)}
                    style={[styles.chip, selected ? styles.chipSelected : null]}
                  >
                    <Text style={[styles.chipText, selected ? styles.chipTextSelected : null]}>
                      {item.name}
                    </Text>
                  </Pressable>
                );
              })}
            {verticals.filter((item) => item.id !== verticalId).length === 0 ? (
              <Text style={styles.errorText}>No other verticals available.</Text>
            ) : null}
          </View>
        </>
      ) : null}

      {!isCrossVertical ? (
        <>
          <Text style={styles.label}>Assignment mode</Text>
          <View style={styles.chipRow}>
            <Pressable
              accessibilityRole="button"
              onPress={() => setMode('EXPLICIT')}
              style={[styles.chip, mode === 'EXPLICIT' ? styles.chipSelected : null]}
            >
              <Text
                style={[
                  styles.chipText,
                  mode === 'EXPLICIT' ? styles.chipTextSelected : null,
                ]}
              >
                Explicit
              </Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              onPress={() => setMode('OPEN')}
              style={[styles.chip, mode === 'OPEN' ? styles.chipSelected : null]}
            >
              <Text
                style={[
                  styles.chipText,
                  mode === 'OPEN' ? styles.chipTextSelected : null,
                ]}
              >
                Open
              </Text>
            </Pressable>
          </View>
        </>
      ) : null}

      <Text style={styles.label}>Description</Text>
      <TextInput
        testID="create-task-description"
        value={description}
        onChangeText={setDescription}
        placeholder="What needs to be done?"
        multiline
        style={styles.input}
      />

      {isCrossVertical ? (
        <>
          <Text style={styles.label}>
            {isHead ? 'Assign to Relevant Heads' : 'Responsible AHs'}
          </Text>
          {ahLoading ? (
            <ActivityIndicator color="#1f2937" />
          ) : (
            <View style={styles.chipRow}>
              {(isHead ? verticalHeads : verticalAhs).map((target) => {
                const selected = selectedIds.includes(target.person_id);
                return (
                  <Pressable
                    key={target.person_id}
                    accessibilityRole="button"
                    onPress={() => toggleVolunteer(target.person_id)}
                    style={[styles.chip, selected ? styles.chipSelected : null]}
                  >
                    <Text
                      style={[
                        styles.chipText,
                        selected ? styles.chipTextSelected : null,
                      ]}
                    >
                      {target.name}
                    </Text>
                  </Pressable>
                );
              })}
              {!ahLoading &&
              (isHead ? verticalHeads : verticalAhs).length === 0 ? (
                <Text style={styles.errorText}>
                  {isHead
                    ? 'No active Heads in the responsible vertical.'
                    : 'No active AHs in the responsible vertical.'}
                </Text>
              ) : null}
            </View>
          )}
          {ahError ? (
            <>
              <Text style={styles.errorText}>{ahError}</Text>
              <Pressable
                accessibilityRole="button"
                onPress={() => setAhRetry((count) => count + 1)}
              >
                <Text style={styles.retryText}>
                  {isHead ? 'Retry Head list' : 'Retry AH list'}
                </Text>
              </Pressable>
            </>
          ) : null}
        </>
      ) : mode === 'EXPLICIT' ? (
        <>
          {isHead ? (
            <>
              <Text style={styles.label}>AHs in your vertical</Text>
              <View style={styles.chipRow}>
                {ownAhOptions.map((ah) => {
                  const selected = selectedIds.includes(ah.id);
                  return (
                    <Pressable
                      key={ah.id}
                      accessibilityRole="button"
                      onPress={() => toggleVolunteer(ah.id)}
                      style={[styles.chip, selected ? styles.chipSelected : null]}
                    >
                      <Text
                        style={[
                          styles.chipText,
                          selected ? styles.chipTextSelected : null,
                        ]}
                      >
                        {ah.name}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
            </>
          ) : null}
          <Text style={styles.label}>Volunteers</Text>
          <View style={styles.chipRow}>
            {volunteers.map((v) => {
              const selected = selectedIds.includes(v.id);
              return (
                <Pressable
                  key={v.id}
                  accessibilityRole="button"
                  onPress={() => toggleVolunteer(v.id)}
                  style={[styles.chip, selected ? styles.chipSelected : null]}
                >
                  <Text
                    style={[
                      styles.chipText,
                      selected ? styles.chipTextSelected : null,
                    ]}
                  >
                    {v.name}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </>
      ) : (
        <>
          <Text style={styles.label}>People needed</Text>
          <TextInput
            testID="create-task-people-needed"
            value={peopleNeeded}
            onChangeText={setPeopleNeeded}
            keyboardType="number-pad"
            style={styles.input}
          />
        </>
      )}

      {validationError ? (
        <Text style={styles.errorText}>{validationError}</Text>
      ) : null}
      {submitError ? <Text style={styles.errorText}>{submitError}</Text> : null}
      {successMessage ? <Text style={styles.successText}>{successMessage}</Text> : null}

      <Button
        testID="create-task-submit"
        label="Create task"
        loading={submitting}
        onPress={() => {
          handleSubmit().catch(() => undefined);
        }}
        style={styles.submitButton}
      />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    padding: 20,
    backgroundColor: '#ffffff',
    flexGrow: 1,
  },
  label: {
    fontSize: 13,
    fontWeight: '600',
    color: '#374151',
    marginTop: 14,
    marginBottom: 6,
  },
  input: {
    borderWidth: 1,
    borderColor: '#d1d5db',
    borderRadius: 8,
    padding: 12,
    fontSize: 16,
    color: '#111827',
  },
  chipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  chip: {
    borderWidth: 1,
    borderColor: '#d1d5db',
    borderRadius: 16,
    paddingVertical: 8,
    paddingHorizontal: 14,
    backgroundColor: '#f9fafb',
  },
  chipSelected: {
    backgroundColor: '#1f2937',
    borderColor: '#1f2937',
  },
  chipText: {
    color: '#111827',
    fontSize: 14,
  },
  chipTextSelected: {
    color: '#ffffff',
    fontWeight: '600',
  },
  errorText: {
    color: '#b91c1c',
    marginTop: 12,
    fontSize: 14,
  },
  retryText: {
    color: '#1d4ed8',
    marginTop: 8,
    fontSize: 14,
    fontWeight: '600',
  },
  successText: {
    color: '#166534',
    marginTop: 12,
    fontSize: 15,
    fontWeight: '600',
  },
  submitButton: {
    marginTop: spacing['5xl'],
  },
});
