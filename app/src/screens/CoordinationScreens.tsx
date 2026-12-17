import React, { useCallback, useEffect, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { newIdempotencyKey } from '../api/client';
import {
  CoordinationDecidedRequest,
  CoordinationOutstandingTask,
  CoordinationPendingRequest,
  CoordinationTrackingResponse,
  Escalation,
  EscalationStatus,
} from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { CoordinationApi } from '../coordination/coordinationApi';
import { ScreenState } from './ScreenState';

type GetToken = () => Promise<string | null>;

async function requireToken(getToken: GetToken): Promise<string> {
  const token = await getToken();
  if (!token) {
    throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
  }
  return token;
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError && error.code ? error.code : fallback;
}

/**
 * Elapsed age since creation. The backend reports seconds; this helper never
 * infers a deadline, pace or overdue state, only the time already observed.
 */
export function formatElapsed(seconds: number): string {
  if (seconds < 60) {
    return 'just now';
  }
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) {
    return `${minutes}m`;
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    const rest = minutes % 60;
    return rest === 0 ? `${hours}h` : `${hours}h ${rest}m`;
  }
  const days = Math.floor(hours / 24);
  const rest = hours % 24;
  return rest === 0 ? `${days}d` : `${days}d ${rest}h`;
}

/**
 * Present stale pending requests first, then the longest-waiting. Staleness is
 * decided by the backend; this only chooses display order.
 */
/** Elapsed seconds since an ISO timestamp; never negative or invented. */
export function escalationAgeSeconds(
  raisedAt: string,
  nowMs: number = Date.now(),
): number {
  const parsed = Date.parse(raisedAt);
  if (Number.isNaN(parsed)) {
    return 0;
  }
  return Math.max(0, Math.floor((nowMs - parsed) / 1000));
}

export function orderPendingRequests(
  items: readonly CoordinationPendingRequest[],
): CoordinationPendingRequest[] {
  return [...items].sort((left, right) => {
    if (left.stale !== right.stale) {
      return left.stale ? -1 : 1;
    }
    if (left.elapsed_seconds !== right.elapsed_seconds) {
      return right.elapsed_seconds - left.elapsed_seconds;
    }
    return left.request_id - right.request_id;
  });
}

const NEXT_STATUS: Record<
  EscalationStatus,
  { status: Exclude<EscalationStatus, 'ESCALATED_TO_FCO'>; label: string } | null
> = {
  ESCALATED_TO_FCO: { status: 'RECEIVED', label: 'Mark received' },
  RECEIVED: { status: 'UNDER_REVIEW', label: 'Mark under review' },
  UNDER_REVIEW: {
    status: 'COORDINATION_IN_PROGRESS',
    label: 'Mark coordination in progress',
  },
  COORDINATION_IN_PROGRESS: { status: 'RESOLVED', label: 'Mark resolved' },
  RESOLVED: null,
};

/**
 * SPEC §5.2-§5.3: FCO records cross-vertical progress without internal task
 * management. The view reports pending/decided requests, aggregate accepted and
 * completed counts, and elapsed age. A nudge is one explicit in-app action.
 */
export function CoordinationScreen({
  api,
  getToken,
}: {
  api: CoordinationApi;
  getToken: GetToken;
}) {
  const [tracking, setTracking] = useState<CoordinationTrackingResponse | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await requireToken(getToken);
      setTracking(await api.tracking(token));
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  const nudge = useCallback(
    async (itemType: 'APPROVAL_REQUEST' | 'TASK', itemId: number) => {
      setMessage('');
      try {
        const token = await requireToken(getToken);
        const result = await api.nudge(
          token,
          { item_type: itemType, item_id: itemId },
          newIdempotencyKey(),
        );
        setMessage(
          `Nudged ${result.notified}, skipped ${result.skipped_person_ids.length}`,
        );
      } catch (caught) {
        setMessage(errorText(caught, 'Could not send the nudge.'));
      }
    },
    [api, getToken],
  );

  if (loading) {
    return <ScreenState status="loading" />;
  }
  if (error) {
    return (
      <ScreenState
        status="error"
        error={error}
        onRetry={() => {
          load().catch(() => undefined);
        }}
      />
    );
  }
  if (!tracking) {
    return <ScreenState status="empty" emptyMessage="Nothing to coordinate." />;
  }

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>Coordination</Text>
      {message ? <Text style={styles.meta}>{message}</Text> : null}

      <Text style={styles.section}>Pending approvals</Text>
      {tracking.pending_requests.length === 0 ? (
        <Text style={styles.meta}>No pending cross-vertical requests.</Text>
      ) : (
        orderPendingRequests(tracking.pending_requests).map(
          (item: CoordinationPendingRequest) => (
            <View key={item.request_id} style={styles.row}>
              <Text style={styles.title}>{item.task_description}</Text>
              {item.stale ? (
                <Text
                  testID={`coordination-stale-${item.request_id}`}
                  style={styles.stale}
                >
                  Stale
                </Text>
              ) : null}
              <Text style={styles.meta}>
                {item.requester_name} · {item.source_vertical_name} →{' '}
                {item.responsible_vertical_name}
              </Text>
              {item.request_message ? (
                <Text style={styles.meta}>{item.request_message}</Text>
              ) : null}
              <Text style={styles.meta}>
                Waiting {formatElapsed(item.elapsed_seconds)}
              </Text>
              <Button
                variant="secondary"
                label="Nudge"
                testID={`coordination-nudge-APPROVAL_REQUEST-${item.request_id}`}
                onPress={() => {
                  nudge('APPROVAL_REQUEST', item.request_id).catch(
                    () => undefined,
                  );
                }}
              />
            </View>
          ),
        )
      )}

      <Text style={styles.section}>Decided requests</Text>
      {tracking.decided_requests.length === 0 ? (
        <Text style={styles.meta}>No decided cross-vertical requests.</Text>
      ) : (
        tracking.decided_requests.map((item: CoordinationDecidedRequest) => (
          <View key={item.request_id} style={styles.row}>
            <Text style={styles.title}>
              Request {item.request_id} · {item.decision}
            </Text>
            <Text style={styles.meta}>
              {item.decider_name} ({item.decider_role})
            </Text>
            <Text style={styles.meta}>{item.decided_at}</Text>
            {item.decision_message ? (
              <Text style={styles.meta}>{item.decision_message}</Text>
            ) : null}
          </View>
        ))
      )}

      <Text style={styles.section}>Outstanding work</Text>
      {tracking.outstanding_tasks.length === 0 ? (
        <Text style={styles.meta}>No outstanding cross-vertical work.</Text>
      ) : (
        tracking.outstanding_tasks.map((item: CoordinationOutstandingTask) => (
          <View key={item.task_id} style={styles.row}>
            <Text style={styles.title}>{item.description}</Text>
            <Text style={styles.meta}>
              {item.source_vertical_name} → {item.responsible_vertical_name}
            </Text>
            <Text style={styles.meta}>
              Open {formatElapsed(item.elapsed_seconds)}
            </Text>
            <Text style={styles.meta}>
              accepted {item.accepted_count} of{' '}
              {item.people_needed_unlimited
                ? 'unlimited'
                : item.people_needed ?? 'unknown'}
              , completed {item.completed_count}
            </Text>
            <Button
              variant="secondary"
              label="Nudge"
              testID={`coordination-nudge-TASK-${item.task_id}`}
              onPress={() => {
                nudge('TASK', item.task_id).catch(() => undefined);
              }}
            />
          </View>
        ))
      )}
    </ScrollView>
  );
}

/** SPEC §5.5: the FCO inbox lists every escalation with its raiser and state. */
export function EscalationInboxScreen({
  api,
  getToken,
  onOpenEscalation,
}: {
  api: CoordinationApi;
  getToken: GetToken;
  onOpenEscalation: (escalationId: number) => void;
}) {
  const [escalations, setEscalations] = useState<Escalation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await requireToken(getToken);
      const response = await api.escalations(token);
      setEscalations(response.escalations);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  if (loading) {
    return <ScreenState status="loading" />;
  }
  if (error) {
    return (
      <ScreenState
        status="error"
        error={error}
        onRetry={() => {
          load().catch(() => undefined);
        }}
      />
    );
  }
  if (escalations.length === 0) {
    return <ScreenState status="empty" emptyMessage="No escalations." />;
  }

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>Escalations</Text>
      {escalations.map((item) => {
        const verticals = item.task
          ? `${item.task.source_vertical_name} → ${item.task.responsible_vertical_name}`
          : null;
        return (
          <Pressable
            key={item.id}
            testID={`escalation-row-${item.id}`}
            accessibilityRole="button"
            onPress={() => onOpenEscalation(item.id)}
            style={styles.row}
          >
            <Text
              testID={`escalation-card-${item.id}-title`}
              style={styles.title}
            >
              {item.title}
            </Text>
            {item.description ? (
              <Text
                testID={`escalation-card-${item.id}-description`}
                style={styles.meta}
              >
                {item.description}
              </Text>
            ) : null}
            <Text
              testID={`escalation-card-${item.id}-status`}
              style={styles.statusChip}
            >
              {item.status}
            </Text>
            <Text
              testID={`escalation-card-${item.id}-raiser`}
              style={styles.meta}
            >
              Raised by {item.raised_by?.name ?? 'unknown'} (
              {item.raised_by?.role ?? 'unknown'})
            </Text>
            {verticals ? (
              <Text
                testID={`escalation-card-${item.id}-verticals`}
                style={styles.meta}
              >
                {verticals}
              </Text>
            ) : null}
            <Text testID={`escalation-card-${item.id}-age`} style={styles.meta}>
              Age {formatElapsed(escalationAgeSeconds(item.raised_at))}
            </Text>
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

/**
 * SPEC §5.5: an FCO handles one escalation by advancing its lifecycle one
 * state at a time and appending coordination actions. A raiser sees status only;
 * the backend decides which shape is returned, and this screen never invents
 * controls for the shorter shape.
 */
export function EscalationDetailScreen({
  api,
  escalationId,
  getToken,
  onBack,
}: {
  api: CoordinationApi;
  escalationId: number;
  getToken: GetToken;
  onBack: () => void;
}) {
  const [escalation, setEscalation] = useState<Escalation | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [details, setDetails] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await requireToken(getToken);
      const response = await api.escalation(token, escalationId);
      setEscalation(response.escalation);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, escalationId, getToken]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  const advance = useCallback(
    async (status: Exclude<EscalationStatus, 'ESCALATED_TO_FCO'>) => {
      setBusy(true);
      setMessage('');
      try {
        const token = await requireToken(getToken);
        await api.updateEscalationStatus(
          token,
          escalationId,
          { status },
          newIdempotencyKey(),
        );
        await load();
      } catch (caught) {
        setMessage(errorText(caught, 'Could not update the escalation.'));
      } finally {
        setBusy(false);
      }
    },
    [api, escalationId, getToken, load],
  );

  const saveAction = useCallback(async () => {
    const trimmed = details.trim();
    if (!trimmed || busy) {
      return;
    }
    setBusy(true);
    setMessage('');
    try {
      const token = await requireToken(getToken);
      await api.addEscalationAction(
        token,
        escalationId,
        { details: trimmed },
        newIdempotencyKey(),
      );
      setDetails('');
      await load();
    } catch (caught) {
      setMessage(errorText(caught, 'Could not record the action.'));
    } finally {
      setBusy(false);
    }
  }, [api, busy, details, escalationId, getToken, load]);

  const fullView = Boolean(escalation?.task);
  const next = escalation ? NEXT_STATUS[escalation.status] : null;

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
      ) : !escalation ? (
        <ScreenState status="empty" emptyMessage="Escalation not found." />
      ) : (
        <>
          <Text style={styles.heading}>Escalation</Text>
          <Text testID="escalation-detail-title" style={styles.title}>
            {escalation.title}
          </Text>
          {escalation.description ? (
            <Text
              testID="escalation-detail-description"
              style={styles.meta}
            >
              {escalation.description}
            </Text>
          ) : null}
          <Text testID="escalation-detail-status" style={styles.statusChip}>
            Status: {escalation.status}
          </Text>
          {escalation.raised_by ? (
            <Text style={styles.meta}>
              Raised by {escalation.raised_by.name} (
              {escalation.raised_by.role})
            </Text>
          ) : null}
          {escalation.task ? (
            <Text style={styles.meta}>
              {escalation.task.source_vertical_name} →{' '}
              {escalation.task.responsible_vertical_name}
            </Text>
          ) : null}
          <Text testID="escalation-detail-age" style={styles.meta}>
            Age {formatElapsed(escalationAgeSeconds(escalation.raised_at))}
          </Text>
          {escalation.task ? (
            <Text style={styles.meta}>{escalation.task.description}</Text>
          ) : null}
          {escalation.task?.request_message ? (
            <Text style={styles.meta}>
              {escalation.task.request_message}
            </Text>
          ) : null}

          {fullView ? (
            <>
              <Text style={styles.section}>Coordination history</Text>
              {(escalation.history ?? []).length === 0 ? (
                <Text style={styles.meta}>No actions recorded yet.</Text>
              ) : (
                (escalation.history ?? []).map((item) => (
                  <View key={item.id} style={styles.row}>
                    <Text style={styles.title}>
                      {item.new_status ?? item.action_type} · {item.actor_name}{' '}
                      ({item.actor_role})
                    </Text>
                    <Text style={styles.meta}>{item.acted_at}</Text>
                    {item.details ? (
                      <Text style={styles.meta}>{item.details}</Text>
                    ) : null}
                  </View>
                ))
              )}
              {(escalation.task_history ?? []).length > 0 ? (
                <>
                  <Text style={styles.section}>Task changes</Text>
                  {(escalation.task_history ?? []).map((item) => (
                    <View key={item.id} style={styles.row}>
                      <Text style={styles.meta}>
                        {item.field_name}: {item.old_value ?? '—'} →{' '}
                        {item.new_value ?? '—'}
                      </Text>
                      <Text style={styles.meta}>{item.changed_at}</Text>
                    </View>
                  ))}
                </>
              ) : null}
              {message ? <Text style={styles.meta}>{message}</Text> : null}
              {next ? (
                <Button
                  label={next.label}
                  testID="escalation-advance"
                  disabled={busy}
                  onPress={() => {
                    advance(next.status).catch(() => undefined);
                  }}
                />
              ) : null}
              {escalation.status !== 'RESOLVED' ? (
                <>
                  <TextInput
                    testID="escalation-action-details"
                    value={details}
                    onChangeText={setDetails}
                    placeholder="Coordination action"
                    style={styles.input}
                    multiline
                  />
                  <Button
                    label="Record action"
                    testID="escalation-action-save"
                    disabled={busy || !details.trim()}
                    onPress={() => {
                      saveAction().catch(() => undefined);
                    }}
                  />
                </>
              ) : null}
            </>
          ) : null}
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
  section: {
    fontSize: 15,
    fontWeight: '700',
    marginTop: 16,
    marginBottom: 4,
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
  stale: {
    fontSize: 12,
    fontWeight: '700',
    color: '#b45309',
    marginTop: 2,
  },
  statusChip: {
    alignSelf: 'flex-start',
    fontSize: 12,
    fontWeight: '700',
    color: '#1d4ed8',
    backgroundColor: '#eff6ff',
    borderRadius: 8,
    paddingHorizontal: 8,
    paddingVertical: 2,
    marginTop: 4,
    overflow: 'hidden',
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
