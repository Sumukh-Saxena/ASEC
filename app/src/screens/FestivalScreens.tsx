import React, { useCallback, useEffect, useRef, useState } from 'react';
import { TasksApi } from '../tasks/tasksApi';
import {
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { newIdempotencyKey } from '../api/client';
import {
  AhContact,
  FestivalAnnouncement,
  FestivalHeadDirectoryEntry,
  FestivalOverviewVertical,
  FestivalTask,
  FestivalTaskAssignee,
  VerticalVolunteer,
} from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { FestivalApi } from '../festival/festivalApi';
import { ScreenState } from './ScreenState';

type GetToken = () => Promise<string | null>;
type Vertical = { id: number; name: string };
export type FestivalTaskListMode = 'assignedByMe' | 'assignedToMe';
export type FestivalAnnouncementMode = 'compose' | 'feed' | 'sent';

async function requireToken(getToken: GetToken): Promise<string> {
  const token = await getToken();
  if (!token) {
    throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
  }
  return token;
}

function useLoad<T>(load: () => Promise<T>) {
  const [value, setValue] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const run = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setValue(await load());
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [load]);

  useEffect(() => {
    run().catch(() => undefined);
  }, [run]);

  return { value, loading, error, reload: run };
}

/**
 * SPEC §4.2: FC/FCO see organisation-wide vertical names, aggregate task
 * progress and the responsible Head. Task detail and volunteer activity are
 * intentionally not part of this read model.
 */
export function FestivalOverviewScreen({
  api,
  getToken,
}: {
  api: FestivalApi;
  getToken: GetToken;
}) {
  const load = useCallback(async () => {
    const token = await requireToken(getToken);
    const response = await api.overview(token);
    return response.verticals;
  }, [api, getToken]);
  const { value: verticals, loading, error, reload } = useLoad(load);
  const [expandedVerticalId, setExpandedVerticalId] = useState<number | null>(
    null,
  );
  const [volunteers, setVolunteers] = useState<VerticalVolunteer[]>([]);
  const [volLoading, setVolLoading] = useState(false);
  const [volError, setVolError] = useState<unknown>(null);

  const toggleVolunteers = useCallback(
    async (verticalId: number) => {
      if (expandedVerticalId === verticalId) {
        setExpandedVerticalId(null);
        setVolunteers([]);
        return;
      }
      if (!api.verticalVolunteers) return;
      setExpandedVerticalId(verticalId);
      setVolunteers([]);
      setVolLoading(true);
      setVolError(null);
      try {
        const token = await requireToken(getToken);
        const res = await api.verticalVolunteers(token, verticalId);
        setVolunteers(res.volunteers);
      } catch (caught) {
        setVolError(caught);
      } finally {
        setVolLoading(false);
      }
    },
    [api, getToken, expandedVerticalId],
  );

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>Festival overview</Text>
      {loading ? (
        <ScreenState status="loading" />
      ) : error ? (
        <ScreenState
          status="error"
          error={error}
          onRetry={() => {
            reload().catch(() => undefined);
          }}
        />
      ) : !verticals || verticals.length === 0 ? (
        <ScreenState status="empty" emptyMessage="No verticals yet." />
      ) : (
        verticals.map((vertical: FestivalOverviewVertical) => (
          <View key={vertical.vertical_id} style={styles.row}>
            <Text style={styles.title}>{vertical.name}</Text>
            <Text style={styles.meta}>
              {vertical.task_progress.total} tasks ·{' '}
              {vertical.task_progress.completed} completed
            </Text>
            <Text style={styles.meta}>
              Head:{' '}
              {vertical.heads.length === 0
                ? 'unassigned'
                : vertical.heads.map((head) => head.name).join(', ')}
            </Text>
            {api.verticalVolunteers ? (
              <Button
                variant="secondary"
                label={
                  expandedVerticalId === vertical.vertical_id
                    ? 'Hide volunteers'
                    : 'View volunteers'
                }
                testID={`overview-volunteers-${vertical.vertical_id}`}
                onPress={() => {
                  toggleVolunteers(vertical.vertical_id).catch(() => undefined);
                }}
              />
            ) : null}
            {expandedVerticalId === vertical.vertical_id ? (
              volLoading ? (
                <Text style={styles.meta}>Loading volunteers...</Text>
              ) : volError ? (
                <Text style={styles.meta}>Could not load volunteers.</Text>
              ) : volunteers.length === 0 ? (
                <Text style={styles.meta}>No active volunteers.</Text>
              ) : (
                volunteers.map((v) => (
                  <View key={v.person_id} style={styles.row}>
                    <Text style={styles.title}>{v.name}</Text>
                    <Text style={styles.meta}>
                      {v.phone ? v.phone : 'No number yet'}
                    </Text>
                    {v.phone ? (
                      <Button
                        variant="secondary"
                        label="Call"
                        testID={`call-volunteer-${v.person_id}`}
                        onPress={() => {
                          Linking.openURL(`tel:${v.phone}`).catch(
                            () => undefined,
                          );
                        }}
                      />
                    ) : null}
                  </View>
                ))
              )
            ) : null}
          </View>
        ))
      )}
    </ScrollView>
  );
}

/**
 * SPEC §4.3: every FC/FCO sees the same organisation-wide active Heads
 * directory, including contact numbers and each Head's verticals.
 */
export function FestivalHeadsDirectoryScreen({
  api,
  getToken,
  verticalIds,
  onSelectVerticalAhContacts,
}: {
  api: FestivalApi;
  getToken: GetToken;
  verticalIds?: number[];
  onSelectVerticalAhContacts?: (verticalId: number) => void;
}) {
  const load = useCallback(async () => {
    const token = await requireToken(getToken);
    const response = await api.heads(token);
    return response.heads;
  }, [api, getToken]);
  const { value: heads, loading, error, reload } = useLoad(load);
  const visibleHeads =
    heads && verticalIds && verticalIds.length > 0
      ? heads.filter((head) =>
          head.verticals.some((vertical) =>
            verticalIds.includes(vertical.vertical_id),
          ),
        )
      : heads;

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>Heads directory</Text>
      {loading ? (
        <ScreenState status="loading" />
      ) : error ? (
        <ScreenState
          status="error"
          error={error}
          onRetry={() => {
            reload().catch(() => undefined);
          }}
        />
      ) : !visibleHeads || visibleHeads.length === 0 ? (
        <ScreenState status="empty" emptyMessage="No active Heads." />
      ) : (
        visibleHeads.map((head: FestivalHeadDirectoryEntry) => (
          <View key={head.person_id} style={styles.row}>
            <Text style={styles.title}>{head.name}</Text>
            <Text style={styles.meta}>{head.phone ? head.phone : 'No number yet'}</Text>
            {head.phone ? (
              <Button
                variant="secondary"
                label="Call"
                testID={`call-head-${head.person_id}`}
                onPress={() => {
                  Linking.openURL(`tel:${head.phone}`).catch(() => undefined);
                }}
              />
            ) : null}
            <Text style={styles.meta}>
              Vertical:{' '}
              {head.verticals.length === 0
                ? 'none'
                : head.verticals.map((vertical) => vertical.name).join(', ')}
            </Text>
            {onSelectVerticalAhContacts
              ? head.verticals.map((vertical) => (
                  <Button
                    key={vertical.vertical_id}
                    variant="secondary"
                    label={
                      head.verticals.length > 1
                        ? `View ${vertical.name} AH contacts`
                        : 'View AH contacts'
                    }
                    testID={`head-ah-contacts-${head.person_id}-${vertical.vertical_id}`}
                    onPress={() =>
                      onSelectVerticalAhContacts(vertical.vertical_id)
                    }
                  />
                ))
              : null}
          </View>
        ))
      )}
    </ScrollView>
  );
}

/**
 * SPEC §5.2: an FCO selects exactly one vertical, then reads that vertical's
 * active AH names and phone numbers. There is no bulk or all-AH option.
 */
export function AhContactLookupScreen({
  api,
  verticals,
  getToken,
  initialVerticalId,
}: {
  api: FestivalApi;
  verticals: Vertical[];
  getToken: GetToken;
  initialVerticalId?: number;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const [contacts, setContacts] = useState<AhContact[]>([]);
  const [volunteers, setVolunteers] = useState<VerticalVolunteer[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const choose = useCallback(
    async (verticalId: number) => {
      setSelected(verticalId);
      setContacts([]);
      setVolunteers([]);
      setLoading(true);
      setError(null);
      try {
        const token = await requireToken(getToken);
        const response = await api.ahContacts(token, verticalId);
        setContacts(response.ah_contacts);
        if (api.verticalVolunteers) {
          const volRes = await api.verticalVolunteers(token, verticalId);
          setVolunteers(volRes.volunteers);
        }
      } catch (caught) {
        setError(caught);
      } finally {
        setLoading(false);
      }
    },
    [api, getToken],
  );

  useEffect(() => {
    if (initialVerticalId !== undefined) {
      choose(initialVerticalId).catch(() => undefined);
    }
  }, [choose, initialVerticalId]);

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>AH contacts</Text>
      <Text style={styles.meta}>Select one vertical</Text>
      {verticals.map((vertical) => (
        <Button
          key={vertical.id}
          variant="secondary"
          label={
            selected === vertical.id ? `✓ ${vertical.name}` : vertical.name
          }
          onPress={() => {
            choose(vertical.id).catch(() => undefined);
          }}
        />
      ))}
      {loading ? <ScreenState status="loading" /> : null}
      {error ? <ScreenState status="error" error={error} /> : null}
      {selected !== null && !loading && !error && contacts.length === 0 ? (
        <ScreenState status="empty" emptyMessage="No active AHs in this vertical." />
      ) : null}
      {contacts.map((contact) => (
        <View key={contact.person_id} style={styles.row}>
          <Text style={styles.title}>{contact.name}</Text>
          <Text style={styles.meta}>{contact.phone ? contact.phone : 'No number yet'}</Text>
          {contact.phone ? (
            <Button
              variant="secondary"
              label="Call"
              testID={`call-ah-${contact.person_id}`}
              onPress={() => {
                Linking.openURL(`tel:${contact.phone}`).catch(() => undefined);
              }}
            />
          ) : null}
        </View>
      ))}
      {selected !== null && !loading && !error && volunteers.length > 0 ? (
        <>
          <Text style={styles.heading}>Volunteers</Text>
          {volunteers.map((volunteer) => (
            <View key={volunteer.person_id} style={styles.row}>
              <Text style={styles.title}>{volunteer.name}</Text>
              <Text style={styles.meta}>
                {volunteer.phone ? volunteer.phone : 'No number yet'}
              </Text>
              {volunteer.phone ? (
                <Button
                  variant="secondary"
                  label="Call"
                  testID={`call-volunteer-${volunteer.person_id}`}
                  onPress={() => {
                    Linking.openURL(`tel:${volunteer.phone}`).catch(
                      () => undefined,
                    );
                  }}
                />
              ) : null}
            </View>
          ))}
        </>
      ) : null}
    </ScrollView>
  );
}

/**
 * SPEC §4.4/§5.6: FC/FCO publish to one, several or all verticals, and keep a
 * private sent view. Everyone else only reads the audience feed addressed to
 * their own current vertical membership.
 */
export function FestivalAnnouncementsScreen({
  api,
  mode,
  verticals,
  getToken,
  canManage = false,
  onOpenCompose,
  onOpenSent,
  onPublished,
  refreshKey = 0,
}: {
  api: FestivalApi;
  mode: FestivalAnnouncementMode;
  verticals: Vertical[];
  getToken: GetToken;
  canManage?: boolean;
  onOpenCompose?: () => void;
  onOpenSent?: () => void;
  onPublished?: () => void;
  refreshKey?: number;
}) {
  const [announcements, setAnnouncements] = useState<FestivalAnnouncement[]>(
    [],
  );
  const [content, setContent] = useState('');
  const [selected, setSelected] = useState<number[]>([]);
  const [allVerticals, setAllVerticals] = useState(false);
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(mode !== 'compose');
  const [error, setError] = useState<unknown>(null);
  const [publishing, setPublishing] = useState(false);
  const publishInFlightRef = useRef(false);
  const publishKeyRef = useRef<{ signature: string; key: string } | null>(
    null,
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await requireToken(getToken);
      const response =
        mode === 'sent'
          ? await api.sentAnnouncements(token)
          : await api.announcementFeed(token);
      setAnnouncements(response.announcements);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, mode]);

  useEffect(() => {
    const shouldLoad = mode === 'feed' || (mode === 'sent' && canManage);
    if (!shouldLoad) {
      return;
    }
    load().catch(() => undefined);
  }, [load, mode, canManage, refreshKey]);

  const publish = useCallback(async () => {
    if (!canManage || !content.trim() || publishInFlightRef.current) {
      return;
    }
    if (!allVerticals && selected.length === 0) {
      setMessage('Select at least one vertical.');
      return;
    }
    const body = {
      content: content.trim(),
      vertical_ids: allVerticals ? null : selected,
      all_verticals: allVerticals,
    };
    const signature = JSON.stringify(body);
    if (publishKeyRef.current?.signature !== signature) {
      publishKeyRef.current = { signature, key: newIdempotencyKey() };
    }
    publishInFlightRef.current = true;
    setPublishing(true);
    try {
      const token = await requireToken(getToken);
      await api.publishAnnouncement(
        token,
        body,
        publishKeyRef.current.key,
      );
      publishKeyRef.current = null;
      setMessage('Announcement sent');
      setContent('');
      setSelected([]);
      setAllVerticals(false);
      onPublished?.();
    } catch (caught) {
      setMessage(
        caught instanceof ApiError && caught.code
          ? caught.code
          : 'Could not publish the announcement.',
      );
    } finally {
      publishInFlightRef.current = false;
      setPublishing(false);
    }
  }, [allVerticals, api, canManage, content, getToken, onPublished, selected]);

  const heading =
    mode === 'compose'
      ? 'Compose announcement'
      : mode === 'sent'
        ? 'Sent announcements'
        : 'Announcements';

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>{heading}</Text>
      {mode === 'feed' && canManage && (onOpenCompose || onOpenSent) ? (
        <>
          {onOpenCompose ? (
            <Button
              variant="secondary"
              label="Compose announcement"
              testID="announcement-open-compose"
              onPress={onOpenCompose}
            />
          ) : null}
          {onOpenSent ? (
            <Button
              variant="secondary"
              label="Sent announcements"
              testID="announcement-open-sent"
              onPress={onOpenSent}
            />
          ) : null}
        </>
      ) : null}
      {mode === 'compose' ? (
        canManage ? (
          <>
            <TextInput
              testID="announcement-content"
              value={content}
              onChangeText={setContent}
              multiline
              placeholder="Announcement"
              style={styles.input}
            />
            {verticals.map((vertical) => (
              <Button
                key={vertical.id}
                variant="secondary"
                label={`${
                  selected.includes(vertical.id) ? '✓ ' : ''
                }${vertical.name}`}
                onPress={() => {
                  setAllVerticals(false);
                  setSelected((current) =>
                    current.includes(vertical.id)
                      ? current.filter((id) => id !== vertical.id)
                      : [...current, vertical.id],
                  );
                }}
              />
            ))}
            <Button
              variant="secondary"
              label={allVerticals ? '✓ All verticals' : 'All verticals'}
              onPress={() => {
                setAllVerticals(true);
                setSelected([]);
              }}
            />
            <Button
              label="Publish"
              testID="announcement-publish"
              loading={publishing}
              disabled={publishing}
              onPress={() => {
                publish().catch(() => undefined);
              }}
            />
            {message ? <Text style={styles.meta}>{message}</Text> : null}
          </>
        ) : (
          <ScreenState
            status="empty"
            emptyMessage="Only FCs and FCOs can publish announcements."
          />
        )
      ) : loading ? (
        <ScreenState status="loading" />
      ) : error ? (
        <ScreenState status="error" error={error} />
      ) : announcements.length === 0 ? (
        <ScreenState status="empty" emptyMessage="No announcements yet." />
      ) : (
        announcements.map((item) => (
          <View key={item.id} style={styles.row}>
            <Text style={styles.title}>{item.sender_name}</Text>
            <Text style={styles.meta}>{item.content}</Text>
            <Text style={styles.meta}>
              {new Date(item.published_at).toLocaleString()}
            </Text>
          </View>
        ))
      )}
    </ScrollView>
  );
}

/**
 * SPEC §4.6: FC assigns one festival-level task to an active Head or FCO.
 * The picker gets its options from the FC-only directory endpoint; the server
 * re-validates every assignment.
 */
export function FestivalTaskCreateScreen({
  api,
  tasksApi,
  getToken,
  onCreated,
}: {
  api: FestivalApi;
  tasksApi?: TasksApi;
  getToken: GetToken;
  onCreated: (taskId?: number) => void;
}) {
  const load = useCallback(async () => {
    const token = await requireToken(getToken);
    const response = await api.taskAssignees(token);
    return response.assignees;
  }, [api, getToken]);
  const { value: assignees, loading, error } = useLoad(load);
  const [selected, setSelected] = useState<number | null>(null);
  const [description, setDescription] = useState('');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const createInFlightRef = useRef(false);
  const createKeyRef = useRef<{ signature: string; key: string } | null>(null);

  const create = useCallback(async () => {
    if (
      selected === null ||
      !description.trim() ||
      createInFlightRef.current
    ) {
      return;
    }
    const body = {
      assignee_person_id: selected,
      description: description.trim(),
    };
    const signature = JSON.stringify(body);
    if (createKeyRef.current?.signature !== signature) {
      createKeyRef.current = { signature, key: newIdempotencyKey() };
    }
    createInFlightRef.current = true;
    setSaving(true);
    setMessage('');
    try {
      const token = await requireToken(getToken);
      let taskId: number | undefined;
      if (tasksApi) {
        const result = await tasksApi.create(token, {
          source_vertical_id: null,
          task_type: 'FESTIVAL',
          assignment_mode: 'EXPLICIT',
          description: body.description,
          assignee_person_ids: [body.assignee_person_id],
        }, createKeyRef.current.key);
        taskId = result.task.id;
      } else {
        await api.createTask(token, body, createKeyRef.current.key);
      }
      createKeyRef.current = null;
      onCreated(taskId);
    } catch (caught) {
      setMessage(
        caught instanceof ApiError && caught.code
          ? caught.code
          : 'Could not assign the task.',
      );
    } finally {
      createInFlightRef.current = false;
      setSaving(false);
    }
  }, [api, tasksApi, description, getToken, onCreated, selected]);

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>Assign festival task</Text>
      {loading ? (
        <ScreenState status="loading" />
      ) : error ? (
        <ScreenState status="error" error={error} />
      ) : !assignees || assignees.length === 0 ? (
        <ScreenState status="empty" emptyMessage="No active Heads or FCOs." />
      ) : (
        assignees.map((assignee: FestivalTaskAssignee) => (
          <Button
            key={assignee.person_id}
            variant="secondary"
            label={`${selected === assignee.person_id ? '✓ ' : ''}${
              assignee.name
            } (${assignee.role})`}
            onPress={() => setSelected(assignee.person_id)}
          />
        ))
      )}
      <TextInput
        testID="festival-task-description"
        value={description}
        onChangeText={setDescription}
        placeholder="Task description"
        style={styles.input}
      />
      <Button
        label="Assign task"
        testID="festival-task-create"
        loading={saving}
        onPress={() => {
          create().catch(() => undefined);
        }}
      />
      {message ? <Text style={styles.meta}>{message}</Text> : null}
    </ScrollView>
  );
}

function statusAction(task: FestivalTask): {
  label: string;
  status: 'IN_PROGRESS' | 'COMPLETED';
} | null {
  if (task.status === 'NOT_STARTED') {
    return { label: 'Start task', status: 'IN_PROGRESS' };
  }
  if (task.status === 'IN_PROGRESS') {
    return { label: 'Complete task', status: 'COMPLETED' };
  }
  return null;
}

/**
 * FC sees only the tasks they assigned and may cancel an unfinished one.
 * A Head/FCO sees only tasks received from FC and may advance status. Neither
 * view offers reassignment, editing or vertical task controls.
 */
export function FestivalTaskListScreen({
  api,
  mode,
  getToken,
  onCreate,
  onOpenTask,
}: {
  api: FestivalApi;
  mode: FestivalTaskListMode;
  getToken: GetToken;
  onCreate?: () => void;
  onOpenTask?: (taskId: number) => void;
}) {
  const [tasks, setTasks] = useState<FestivalTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const inFlightRef = useRef(false);
  const actionKeyRef = useRef<{ signature: string; key: string } | null>(
    null,
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await requireToken(getToken);
      const response =
        mode === 'assignedByMe'
          ? await api.assignedTasksByMe(token)
          : await api.assignedTasksToMe(token);
      setTasks(response.festival_tasks);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, mode]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  const cancel = useCallback(
    async (taskId: number) => {
      if (inFlightRef.current) {
        return;
      }
      const signature = `cancel:${taskId}`;
      if (actionKeyRef.current?.signature !== signature) {
        actionKeyRef.current = { signature, key: newIdempotencyKey() };
      }
      inFlightRef.current = true;
      setBusy(true);
      setMessage('');
      try {
        const token = await requireToken(getToken);
        await api.cancelTask(token, taskId, {}, actionKeyRef.current.key);
        actionKeyRef.current = null;
        await load();
      } catch (caught) {
        setMessage(
          caught instanceof ApiError && caught.code
            ? caught.code
            : 'Could not cancel the task.',
        );
      } finally {
        inFlightRef.current = false;
        setBusy(false);
      }
    },
    [api, getToken, load],
  );

  const advance = useCallback(
    async (task: FestivalTask) => {
      const action = statusAction(task);
      if (!action || inFlightRef.current) {
        return;
      }
      const signature = `status:${task.id}:${action.status}`;
      if (actionKeyRef.current?.signature !== signature) {
        actionKeyRef.current = { signature, key: newIdempotencyKey() };
      }
      inFlightRef.current = true;
      setBusy(true);
      setMessage('');
      try {
        const token = await requireToken(getToken);
        await api.updateTaskStatus(
          token,
          task.id,
          { status: action.status },
          actionKeyRef.current.key,
        );
        actionKeyRef.current = null;
        await load();
      } catch (caught) {
        setMessage(
          caught instanceof ApiError && caught.code
            ? caught.code
            : 'Could not update the task.',
        );
      } finally {
        inFlightRef.current = false;
        setBusy(false);
      }
    },
    [api, getToken, load],
  );

  const heading =
    mode === 'assignedByMe' ? 'Tasks I assigned' : 'Tasks from FC';

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>{heading}</Text>
      {onCreate ? (
        <Button variant="secondary" label="Assign task" onPress={onCreate} />
      ) : null}
      {message ? <Text style={styles.meta}>{message}</Text> : null}
      {loading ? (
        <ScreenState status="loading" />
      ) : error ? (
        <ScreenState status="error" error={error} />
      ) : tasks.length === 0 ? (
        <ScreenState status="empty" emptyMessage="No festival tasks yet." />
      ) : (
        tasks.map((item: FestivalTask) => {
          const action = mode === 'assignedToMe' ? statusAction(item) : null;
          const cancellable =
            mode === 'assignedByMe' &&
            item.status !== 'COMPLETED' &&
            item.status !== 'CANCELLED';
          return (
            <Pressable
              key={item.id}
              testID={`festival-task-row-${item.id}`}
              onPress={() => onOpenTask?.(item.id)}
              style={styles.row}
            >
              <Text style={styles.title}>{item.description}</Text>
              <Text style={styles.meta}>
                {item.assignee.name} · {item.status}
              </Text>
              {cancellable ? (
                <Button
                  variant="destructive"
                  label="Cancel task"
                  testID={`festival-task-cancel-${item.id}`}
                  disabled={busy}
                  onPress={() => {
                    cancel(item.id).catch(() => undefined);
                  }}
                />
              ) : null}
              {action ? (
                <Button
                  label={action.label}
                  testID={`festival-task-status-${item.id}`}
                  disabled={busy}
                  onPress={() => {
                    advance(item).catch(() => undefined);
                  }}
                />
              ) : null}
            </Pressable>
          );
        })
      )}
    </ScrollView>
  );
}

/**
 * One task's recorded fields: who assigned it, to whom, status, timestamps and
 * any cancellation record. Controls remain limited to the FC cancellation and
 * the assignee's status update; there is no reassignment path.
 */
export function FestivalTaskDetailScreen({
  api,
  mode,
  taskId,
  getToken,
  onBack,
}: {
  api: FestivalApi;
  mode: FestivalTaskListMode;
  taskId: number;
  getToken: GetToken;
  onBack: () => void;
}) {
  const [task, setTask] = useState<FestivalTask | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [reason, setReason] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const inFlightRef = useRef(false);
  const actionKeyRef = useRef<{ signature: string; key: string } | null>(
    null,
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await requireToken(getToken);
      const response =
        mode === 'assignedByMe'
          ? await api.assignedTasksByMe(token)
          : await api.assignedTasksToMe(token);
      setTask(
        response.festival_tasks.find((item) => item.id === taskId) ?? null,
      );
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, mode, taskId]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  const cancel = useCallback(async () => {
    if (inFlightRef.current) {
      return;
    }
    const trimmed = reason.trim();
    const body = trimmed === '' ? {} : { reason: trimmed };
    const signature = `cancel:${taskId}:${JSON.stringify(body)}`;
    if (actionKeyRef.current?.signature !== signature) {
      actionKeyRef.current = { signature, key: newIdempotencyKey() };
    }
    inFlightRef.current = true;
    setBusy(true);
    setMessage('');
    try {
      const token = await requireToken(getToken);
      await api.cancelTask(token, taskId, body, actionKeyRef.current.key);
      actionKeyRef.current = null;
      setReason('');
      await load();
    } catch (caught) {
      setMessage(
        caught instanceof ApiError && caught.code
          ? caught.code
          : 'Could not cancel the task.',
      );
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  }, [api, getToken, load, reason, taskId]);

  const advance = useCallback(async () => {
    if (!task || inFlightRef.current) {
      return;
    }
    const action = statusAction(task);
    if (!action) {
      return;
    }
    const signature = `status:${task.id}:${action.status}`;
    if (actionKeyRef.current?.signature !== signature) {
      actionKeyRef.current = { signature, key: newIdempotencyKey() };
    }
    inFlightRef.current = true;
    setBusy(true);
    setMessage('');
    try {
      const token = await requireToken(getToken);
      await api.updateTaskStatus(
        token,
        task.id,
        { status: action.status },
        actionKeyRef.current.key,
      );
      actionKeyRef.current = null;
      await load();
    } catch (caught) {
      setMessage(
        caught instanceof ApiError && caught.code
          ? caught.code
          : 'Could not update the task.',
      );
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  }, [api, getToken, load, task]);

  const action = task && mode === 'assignedToMe' ? statusAction(task) : null;
  const cancellable =
    !!task &&
    mode === 'assignedByMe' &&
    task.status !== 'COMPLETED' &&
    task.status !== 'CANCELLED';

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Button variant="secondary" label="‹ Back" onPress={onBack} />
      {loading ? (
        <ScreenState status="loading" />
      ) : error ? (
        <ScreenState status="error" error={error} />
      ) : !task ? (
        <ScreenState status="empty" emptyMessage="Task not found." />
      ) : (
        <>
          <Text style={styles.heading}>Festival task</Text>
          <Text style={styles.title}>{task.description}</Text>
          <Text style={styles.meta}>Status: {task.status}</Text>
          <Text style={styles.meta}>Assigned by: {task.assigner.name}</Text>
          <Text style={styles.meta}>Assigned to: {task.assignee.name}</Text>
          <Text style={styles.meta}>Created: {task.created_at}</Text>
          <Text style={styles.meta}>Updated: {task.updated_at}</Text>
          {task.status === 'CANCELLED' ? (
            <Text style={styles.meta}>
              Cancelled
              {task.cancelled_at ? ` at ${task.cancelled_at}` : ''}
              {task.cancellation_reason
                ? `: ${task.cancellation_reason}`
                : ''}
            </Text>
          ) : null}
          {cancellable ? (
            <>
              <TextInput
                testID="festival-task-cancel-reason"
                value={reason}
                onChangeText={setReason}
                placeholder="Cancellation reason (optional)"
                style={styles.input}
              />
              <Button
                variant="destructive"
                label="Cancel task"
                testID={`festival-task-cancel-${task.id}`}
                disabled={busy}
                onPress={() => {
                  cancel().catch(() => undefined);
                }}
              />
            </>
          ) : null}
          {action ? (
            <Button
              label={action.label}
              testID={`festival-task-status-${task.id}`}
              disabled={busy}
              onPress={() => {
                advance().catch(() => undefined);
              }}
            />
          ) : null}
          {message ? <Text style={styles.meta}>{message}</Text> : null}
        </>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  scroll: {
    flex: 1,
    backgroundColor: '#ffffff',
  },
  container: {
    flexGrow: 1,
    padding: 16,
    paddingBottom: 32,
  },
  heading: {
    fontSize: 20,
    fontWeight: '700',
    marginBottom: 12,
    color: '#111827',
  },
  title: {
    fontSize: 16,
    fontWeight: '600',
    color: '#111827',
    marginBottom: 4,
  },
  meta: {
    fontSize: 13,
    color: '#4b5563',
    marginTop: 2,
  },
  row: {
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: '#e5e7eb',
  },
  input: {
    borderWidth: 1,
    borderColor: '#d1d5db',
    borderRadius: 8,
    padding: 10,
    marginTop: 8,
    marginBottom: 8,
    color: '#111827',
  },
});
