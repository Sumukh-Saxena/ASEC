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
import {
  CoordinationDecidedRequest,
  CoordinationOutstandingTask,
  CoordinationPendingRequest,
  CoordinationTaskDetail,
  CoordinationTrackingResponse,
  Escalation,
  EscalationStatus,
} from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { StatusChip } from '../components/StatusChip';
import { CoordinationApi } from '../coordination/coordinationApi';
import {
  escalationStatusKind,
  StatusKind,
  statusTone,
} from '../theme/status';
import { ageSecondsFromIso, formatElapsed } from '../utils/time';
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

export { formatElapsed };

/** Elapsed seconds since an ISO timestamp; never negative or invented. */
export const escalationAgeSeconds = ageSecondsFromIso;

/**
 * Present stale pending requests first, then the longest-waiting. Staleness is
 * decided by the backend; this only chooses display order.
 */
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

export type TrackingListEntry =
  | { kind: 'pending'; key: string; item: CoordinationPendingRequest }
  | { kind: 'decided'; key: string; item: CoordinationDecidedRequest }
  | { kind: 'outstanding'; key: string; item: CoordinationOutstandingTask };

/**
 * One unified coordination list: stale pending requests first, then the
 * longest-waiting pending requests, outstanding work and decided requests.
 */
export function orderTrackingEntries(
  tracking: CoordinationTrackingResponse,
): TrackingListEntry[] {
  const pending = orderPendingRequests(tracking.pending_requests).map(
    (item): TrackingListEntry => ({
      kind: 'pending',
      key: `pending-${item.request_id}`,
      item,
    }),
  );
  const outstanding = [...tracking.outstanding_tasks]
    .sort((left, right) => {
      if (left.elapsed_seconds !== right.elapsed_seconds) {
        return right.elapsed_seconds - left.elapsed_seconds;
      }
      return left.task_id - right.task_id;
    })
    .map(
      (item): TrackingListEntry => ({
        kind: 'outstanding',
        key: `outstanding-${item.task_id}`,
        item,
      }),
    );
  const decided = [...tracking.decided_requests]
    .sort((left, right) => {
      const byDecided = left.decided_at.localeCompare(right.decided_at);
      if (byDecided !== 0) return byDecided;
      return left.request_id - right.request_id;
    })
    .map(
      (item): TrackingListEntry => ({
        kind: 'decided',
        key: `decided-${item.request_id}`,
        item,
      }),
    );
  return [...pending, ...outstanding, ...decided];
}

export interface EscalationStepDefinition {
  status: EscalationStatus;
  label: string;
  meaning: string;
}

/** SPEC §5.5 neutral status labels, with one-line meanings for the indicator. */
export const ESCALATION_STEPS: readonly EscalationStepDefinition[] = [
  {
    status: 'ESCALATED_TO_FCO',
    label: 'Escalated to FCO',
    meaning: 'Raised by a Head or AH for FCO coordination.',
  },
  {
    status: 'RECEIVED',
    label: 'Received',
    meaning: 'FCO has acknowledged the escalation.',
  },
  {
    status: 'UNDER_REVIEW',
    label: 'Under Review',
    meaning: 'FCO is reviewing the task and its history.',
  },
  {
    status: 'COORDINATION_IN_PROGRESS',
    label: 'Coordination in Progress',
    meaning: 'Verticals are working through the issue together.',
  },
  {
    status: 'RESOLVED',
    label: 'Resolved',
    meaning: 'Outcome recorded and the escalation closed.',
  },
];

const ESCALATION_STATUS_ORDER: readonly EscalationStatus[] =
  ESCALATION_STEPS.map((step) => step.status);

const NEXT_STATUS: Record<
  EscalationStatus,
  { status: Exclude<EscalationStatus, 'ESCALATED_TO_FCO'>; label: string } | null
> = {
  ESCALATED_TO_FCO: { status: 'RECEIVED', label: 'Mark received' },
  RECEIVED: { status: 'UNDER_REVIEW', label: 'Mark under review' },
  UNDER_REVIEW: {
    status: 'COORDINATION_IN_PROGRESS',
    label: 'Start coordination',
  },
  COORDINATION_IN_PROGRESS: { status: 'RESOLVED', label: 'Mark resolved' },
  RESOLVED: null,
};

function trackingStatusKind(
  entry: TrackingListEntry,
): StatusKind {
  if (entry.kind === 'pending') {
    return entry.item.stale ? 'stale' : 'pending';
  }
  if (entry.kind === 'decided') {
    return entry.item.decision.trim().toUpperCase() === 'APPROVED'
      ? 'approved'
      : 'denied';
  }
  return entry.item.accepted_count > 0 ? 'in_progress' : 'open';
}

/**
 * SPEC §5.2-§5.3: FCO records cross-vertical progress without internal task
 * management. One list reports pending/decided requests, aggregate accepted and
 * completed counts, and elapsed age; stale items come first with a short legend.
 * A nudge is one explicit in-app action.
 */
export function CoordinationScreen({
  api,
  getToken,
  onOpenTaskDetail,
}: {
  api: CoordinationApi;
  getToken: GetToken;
  onOpenTaskDetail?: (taskId: number) => void;
}) {
  const [tracking, setTracking] = useState<CoordinationTrackingResponse | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState('');
  const [overrideRequestId, setOverrideRequestId] = useState<number | null>(
    null,
  );
  const [overrideNote, setOverrideNote] = useState('');
  const [overrideBusy, setOverrideBusy] = useState(false);
  const [nudgeBusy, setNudgeBusy] = useState(false);
  const nudgeInFlightRef = useRef(false);
  const nudgeKeyRef = useRef<{ signature: string; key: string } | null>(
    null,
  );
  const overrideInFlightRef = useRef(false);
  const overrideKeyRef = useRef<{ signature: string; key: string } | null>(
    null,
  );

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
      if (nudgeInFlightRef.current) {
        return;
      }
      const body = { item_type: itemType, item_id: itemId };
      const signature = JSON.stringify(body);
      if (nudgeKeyRef.current?.signature !== signature) {
        nudgeKeyRef.current = { signature, key: newIdempotencyKey() };
      }
      nudgeInFlightRef.current = true;
      setNudgeBusy(true);
      setMessage('');
      try {
        const token = await requireToken(getToken);
        const result = await api.nudge(
          token,
          body,
          nudgeKeyRef.current.key,
        );
        nudgeKeyRef.current = null;
        setMessage(
          `Nudged ${result.notified}, skipped ${result.skipped_person_ids.length}`,
        );
      } catch (caught) {
        setMessage(errorText(caught, 'Could not send the nudge.'));
      } finally {
        nudgeInFlightRef.current = false;
        setNudgeBusy(false);
      }
    },
    [api, getToken],
  );

  const confirmOverride = useCallback(
    async (requestId: number) => {
      if (overrideInFlightRef.current) {
        return;
      }
      const trimmed = overrideNote.trim();
      const body = {
        decision: 'APPROVED' as const,
        ...(trimmed ? { message: trimmed } : {}),
      };
      const signature = JSON.stringify({ requestId, ...body });
      if (overrideKeyRef.current?.signature !== signature) {
        overrideKeyRef.current = { signature, key: newIdempotencyKey() };
      }
      overrideInFlightRef.current = true;
      setOverrideBusy(true);
      setMessage('');
      try {
        const token = await requireToken(getToken);
        await api.overrideApproval(
          token,
          requestId,
          body,
          overrideKeyRef.current.key,
        );
        overrideKeyRef.current = null;
        setOverrideRequestId(null);
        setOverrideNote('');
        setMessage('Request override approved.');
        await load();
      } catch (caught) {
        setMessage(errorText(caught, 'Could not override the denial.'));
      } finally {
        overrideInFlightRef.current = false;
        setOverrideBusy(false);
      }
    },
    [api, getToken, load, overrideNote],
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

  const entries = orderTrackingEntries(tracking);
  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.container}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.heading}>Coordination</Text>
      <Text testID="coordination-legend" style={styles.legend}>
        Pending = awaiting a decision · Stale = pending longer than the stale
        threshold · Approved / Denied = decided request · Open / In progress =
        outstanding work
      </Text>
      {message ? <Text style={styles.meta}>{message}</Text> : null}

      {entries.length === 0 ? (
        <Text style={styles.meta}>Nothing to coordinate.</Text>
      ) : (
        entries.map((entry) => {
          if (entry.kind === 'pending') {
            const item = entry.item;
            return (
              <View
                key={entry.key}
                testID={`coordination-entry-pending-${item.request_id}`}
                style={styles.row}
              >
                <View style={styles.rowHeader}>
                  <Text style={styles.title}>{item.task_description}</Text>
                  <StatusChip
                    kind={trackingStatusKind(entry)}
                    testID={`coordination-status-pending-${item.request_id}`}
                  />
                </View>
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
                  disabled={nudgeBusy}
                  onPress={() => {
                    nudge('APPROVAL_REQUEST', item.request_id).catch(
                      () => undefined,
                    );
                  }}
                />
                {onOpenTaskDetail ? (
                  <Button
                    variant="secondary"
                    label="View task"
                    testID={`coordination-view-task-pending-${item.request_id}`}
                    onPress={() => onOpenTaskDetail(item.task_id)}
                  />
                ) : null}
              </View>
            );
          }
          if (entry.kind === 'decided') {
            const item = entry.item;
            const isDenied =
              item.decision.trim().toUpperCase() === 'DENIED';
            const confirmingOverride = overrideRequestId === item.request_id;
            return (
              <View
                key={entry.key}
                testID={`coordination-entry-decided-${item.request_id}`}
                style={styles.row}
              >
                <View style={styles.rowHeader}>
                  <Text style={styles.title}>Request {item.request_id}</Text>
                  <StatusChip
                    kind={trackingStatusKind(entry)}
                    testID={`coordination-status-decided-${item.request_id}`}
                  />
                </View>
                <Text style={styles.meta}>
                  {item.decider_name} ({item.decider_role})
                </Text>
                <Text style={styles.meta}>{item.decided_at}</Text>
                {item.decision_message ? (
                  <Text style={styles.meta}>{item.decision_message}</Text>
                ) : null}
                {onOpenTaskDetail ? (
                  <Button
                    variant="secondary"
                    label="View task"
                    testID={`coordination-view-task-decided-${item.request_id}`}
                    onPress={() => onOpenTaskDetail(item.task_id)}
                  />
                ) : null}
                {isDenied && !confirmingOverride ? (
                  <Button
                    variant="secondary"
                    label="Override denial"
                    testID={`coordination-override-start-${item.request_id}`}
                    onPress={() => {
                      setOverrideRequestId(item.request_id);
                      setOverrideNote('');
                    }}
                  />
                ) : null}
                {isDenied && confirmingOverride ? (
                  <View
                    testID={`coordination-override-panel-${item.request_id}`}
                    style={styles.actionForm}
                  >
                    <Text style={styles.meta}>
                      Confirm overriding this denied request to Approved?
                    </Text>
                    <TextInput
                      testID={`coordination-override-note-${item.request_id}`}
                      value={overrideNote}
                      onChangeText={setOverrideNote}
                      placeholder="Override reason (optional)"
                      style={styles.input}
                    />
                    <Button
                      label="Confirm approve override"
                      testID={`coordination-override-confirm-${item.request_id}`}
                      disabled={overrideBusy}
                      onPress={() => {
                        confirmOverride(item.request_id).catch(
                          () => undefined,
                        );
                      }}
                    />
                    <Button
                      variant="secondary"
                      label="Cancel"
                      testID={`coordination-override-cancel-${item.request_id}`}
                      disabled={overrideBusy}
                      onPress={() => {
                        setOverrideRequestId(null);
                        setOverrideNote('');
                      }}
                    />
                  </View>
                ) : null}
              </View>
            );
          }
          const item = entry.item;
          return (
            <View
              key={entry.key}
              testID={`coordination-entry-outstanding-${item.task_id}`}
              style={styles.row}
            >
              <View style={styles.rowHeader}>
                <Text style={styles.title}>{item.description}</Text>
                <StatusChip
                  kind={trackingStatusKind(entry)}
                  testID={`coordination-status-outstanding-${item.task_id}`}
                />
              </View>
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
                disabled={nudgeBusy}
                onPress={() => {
                  nudge('TASK', item.task_id).catch(() => undefined);
                }}
              />
              {onOpenTaskDetail ? (
                <Button
                  variant="secondary"
                  label="View task"
                  testID={`coordination-view-task-outstanding-${item.task_id}`}
                  onPress={() => onOpenTaskDetail(item.task_id)}
                />
              ) : null}
            </View>
          );
        })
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
            <View style={styles.chipWrap}>
              <StatusChip
                kind={escalationStatusKind(item.status)}
                testID={`escalation-card-${item.id}-status`}
              />
            </View>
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
              Age {formatElapsed(ageSecondsFromIso(item.raised_at))}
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
  onOpenTaskDetail,
  onOpenHeadsContacts,
}: {
  api: CoordinationApi;
  escalationId: number;
  getToken: GetToken;
  onBack: () => void;
  onOpenTaskDetail?: (taskId: number) => void;
  onOpenHeadsContacts?: (verticalIds: number[]) => void;
}) {
  const [escalation, setEscalation] = useState<Escalation | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [details, setDetails] = useState('');
  const [resolveNote, setResolveNote] = useState('');
  const [confirmingOverride, setConfirmingOverride] = useState(false);
  const [overrideNote, setOverrideNote] = useState('');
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
    async (
      status: Exclude<EscalationStatus, 'ESCALATED_TO_FCO'>,
      note?: string,
    ) => {
      if (inFlightRef.current) {
        return;
      }
      const body = note ? { status, note } : { status };
      const signature = JSON.stringify({
        action: 'advance',
        escalationId,
        ...body,
      });
      if (actionKeyRef.current?.signature !== signature) {
        actionKeyRef.current = { signature, key: newIdempotencyKey() };
      }
      inFlightRef.current = true;
      setBusy(true);
      setMessage('');
      try {
        const token = await requireToken(getToken);
        await api.updateEscalationStatus(
          token,
          escalationId,
          body,
          actionKeyRef.current.key,
        );
        actionKeyRef.current = null;
        if (note) {
          setResolveNote('');
        }
        await load();
      } catch (caught) {
        setMessage(errorText(caught, 'Could not update the escalation.'));
      } finally {
        inFlightRef.current = false;
        setBusy(false);
      }
    },
    [api, escalationId, getToken, load],
  );

  const nudgeEscalation = useCallback(async () => {
    if (!escalation?.task || inFlightRef.current) {
      return;
    }
    const useApproval =
      Boolean(escalation.approval_request_id) &&
      escalation.task.approval_state === 'PENDING';
    const body = {
      item_type: (useApproval ? 'APPROVAL_REQUEST' : 'TASK') as
        | 'APPROVAL_REQUEST'
        | 'TASK',
      item_id: useApproval
        ? Number(escalation.approval_request_id)
        : escalation.task.id,
    };
    const signature = JSON.stringify({ action: 'nudge', ...body });
    if (actionKeyRef.current?.signature !== signature) {
      actionKeyRef.current = { signature, key: newIdempotencyKey() };
    }
    inFlightRef.current = true;
    setBusy(true);
    setMessage('');
    try {
      const token = await requireToken(getToken);
      const result = await api.nudge(
        token,
        body,
        actionKeyRef.current.key,
      );
      actionKeyRef.current = null;
      setMessage(
        `Nudged ${result.notified}, skipped ${result.skipped_person_ids.length}`,
      );
    } catch (caught) {
      setMessage(errorText(caught, 'Could not send the nudge.'));
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  }, [api, escalation, getToken]);

  const confirmEscalationOverride = useCallback(async () => {
    if (!escalation?.approval_request_id || inFlightRef.current) {
      return;
    }
    const trimmed = overrideNote.trim();
    const body = {
      decision: 'APPROVED' as const,
      ...(trimmed ? { message: trimmed } : {}),
    };
    const signature = JSON.stringify({
      action: 'override',
      requestId: escalation.approval_request_id,
      ...body,
    });
    if (actionKeyRef.current?.signature !== signature) {
      actionKeyRef.current = { signature, key: newIdempotencyKey() };
    }
    inFlightRef.current = true;
    setBusy(true);
    setMessage('');
    try {
      const token = await requireToken(getToken);
      await api.overrideApproval(
        token,
        escalation.approval_request_id,
        body,
        actionKeyRef.current.key,
      );
      actionKeyRef.current = null;
      setConfirmingOverride(false);
      setOverrideNote('');
      setMessage('Request override approved.');
      await load();
    } catch (caught) {
      setMessage(errorText(caught, 'Could not override the denial.'));
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  }, [api, escalation, getToken, load, overrideNote]);

  const saveAction = useCallback(async () => {
    const trimmed = details.trim();
    if (!trimmed || inFlightRef.current) {
      return;
    }
    const body = { details: trimmed };
    const signature = JSON.stringify({
      action: 'note',
      escalationId,
      ...body,
    });
    if (actionKeyRef.current?.signature !== signature) {
      actionKeyRef.current = { signature, key: newIdempotencyKey() };
    }
    inFlightRef.current = true;
    setBusy(true);
    setMessage('');
    try {
      const token = await requireToken(getToken);
      await api.addEscalationAction(
        token,
        escalationId,
        body,
        actionKeyRef.current.key,
      );
      actionKeyRef.current = null;
      setDetails('');
      await load();
    } catch (caught) {
      setMessage(errorText(caught, 'Could not record the action.'));
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  }, [api, details, escalationId, getToken, load]);

  const fullView = Boolean(escalation?.task);
  const next = escalation ? NEXT_STATUS[escalation.status] : null;
  const currentIndex = escalation
    ? ESCALATION_STATUS_ORDER.indexOf(escalation.status)
    : -1;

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
          <View style={styles.detailStatusRow}>
            <Text style={styles.meta}>Status</Text>
            <StatusChip
              kind={escalationStatusKind(escalation.status)}
              testID="escalation-detail-status"
            />
          </View>
          <View testID="escalation-steps" style={styles.steps}>
            {ESCALATION_STEPS.map((step, index) => {
              const completed = currentIndex >= 0 && index < currentIndex;
              const current = index === currentIndex;
              return (
                <View
                  key={step.status}
                  testID={`escalation-step-${step.status}`}
                  accessibilityState={{ selected: current }}
                  style={[
                    styles.step,
                    current ? styles.stepCurrent : null,
                    completed ? styles.stepCompleted : null,
                  ]}
                >
                  <Text
                    testID={`escalation-step-${step.status}-label`}
                    style={[
                      styles.stepLabel,
                      current ? styles.stepLabelCurrent : null,
                    ]}
                  >
                    {completed ? '✓ ' : ''}
                    {step.label}
                  </Text>
                  <Text
                    testID={`escalation-step-${step.status}-meaning`}
                    style={styles.stepMeaning}
                  >
                    {step.meaning}
                  </Text>
                </View>
              );
            })}
          </View>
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
            Age {formatElapsed(ageSecondsFromIso(escalation.raised_at))}
          </Text>
          {escalation.task ? (
            <Text style={styles.meta}>{escalation.task.description}</Text>
          ) : null}
          {escalation.task?.request_message ? (
            <Text style={styles.meta}>
              {escalation.task.request_message}
            </Text>
          ) : null}
          {fullView && escalation.task && onOpenTaskDetail ? (
            <Button
              variant="secondary"
              label="View task"
              testID="escalation-view-task"
              onPress={() => onOpenTaskDetail(escalation.task!.id)}
            />
          ) : null}
          {fullView && escalation.task && onOpenHeadsContacts ? (
            <Button
              variant="secondary"
              label="Involved Heads' contacts"
              testID="escalation-heads-contacts"
              onPress={() =>
                onOpenHeadsContacts([
                  escalation.task!.source_vertical_id,
                  escalation.task!.responsible_vertical_id,
                ])
              }
            />
          ) : null}
          {fullView &&
          escalation.task &&
          ((escalation.approval_request_id &&
            escalation.task.approval_state === 'PENDING') ||
            (escalation.task.cancellation === 'ACTIVE' &&
              (escalation.task.approval_state === 'APPROVED' ||
                escalation.task.approval_state === 'NOT_REQUIRED'))) ? (
            <Button
              variant="secondary"
              label="Send nudge"
              testID="escalation-nudge"
              disabled={busy}
              onPress={() => {
                nudgeEscalation().catch(() => undefined);
              }}
            />
          ) : null}
          {fullView &&
          escalation.approval_request_id &&
          escalation.task?.approval_state === 'DENIED' ? (
            confirmingOverride ? (
              <View
                testID="escalation-override-panel"
                style={styles.actionForm}
              >
                <Text style={styles.meta}>
                  Confirm overriding this denied request to Approved?
                </Text>
                <TextInput
                  testID="escalation-override-note"
                  value={overrideNote}
                  onChangeText={setOverrideNote}
                  placeholder="Override reason (optional)"
                  style={styles.input}
                />
                <Button
                  label="Confirm approve override"
                  testID="escalation-override-confirm"
                  disabled={busy}
                  onPress={() => {
                    confirmEscalationOverride().catch(() => undefined);
                  }}
                />
                <Button
                  variant="secondary"
                  label="Cancel"
                  testID="escalation-override-cancel"
                  disabled={busy}
                  onPress={() => {
                    setConfirmingOverride(false);
                    setOverrideNote('');
                  }}
                />
              </View>
            ) : (
              <Button
                variant="secondary"
                label="Override denial"
                testID="escalation-override-start"
                onPress={() => {
                  setConfirmingOverride(true);
                  setOverrideNote('');
                }}
              />
            )
          ) : null}

          {fullView ? (
            <>
              <Text style={styles.section}>Coordination history</Text>
              {(escalation.history ?? []).length === 0 ? (
                <Text style={styles.meta}>No actions recorded yet.</Text>
              ) : (
                <View testID="escalation-timeline" style={styles.timeline}>
                  {(escalation.history ?? []).map((item) => (
                    <View
                      key={item.id}
                      testID={`escalation-timeline-item-${item.id}`}
                      style={styles.timelineItem}
                    >
                      <View style={styles.timelineDot} />
                      <View style={styles.timelineBody}>
                        <Text style={styles.timelineTitle}>
                          {item.new_status
                            ? statusTone(
                                escalationStatusKind(item.new_status),
                              ).label
                            : item.action_type}{' '}
                          · {item.actor_name} ({item.actor_role})
                        </Text>
                        <Text style={styles.timelineMeta}>
                          {item.acted_at}
                        </Text>
                        {item.details ? (
                          <Text style={styles.timelineMeta}>
                            {item.details}
                          </Text>
                        ) : null}
                      </View>
                    </View>
                  ))}
                </View>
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
                next.status === 'RESOLVED' ? (
                  (() => {
                    const hasNote = (escalation.history ?? []).some(
                      (item) =>
                        item.action_type === 'COORDINATION_NOTE' &&
                        Boolean(item.details),
                    );
                    const trimmedNote = resolveNote.trim();
                    const needsNote = !hasNote;
                    return (
                      <View style={styles.actionForm}>
                        <TextInput
                          testID="escalation-resolve-note"
                          value={resolveNote}
                          onChangeText={setResolveNote}
                          placeholder={
                            needsNote
                              ? 'Resolution note (required)'
                              : 'Resolution note (optional)'
                          }
                          style={styles.input}
                          multiline
                        />
                        <Button
                          label={
                            needsNote ? 'Resolve with note' : next.label
                          }
                          testID="escalation-advance"
                          disabled={busy || (needsNote && !trimmedNote)}
                          onPress={() => {
                            advance(
                              'RESOLVED',
                              trimmedNote || undefined,
                            ).catch(() => undefined);
                          }}
                        />
                      </View>
                    );
                  })()
                ) : (
                  <Button
                    label={next.label}
                    testID="escalation-advance"
                    disabled={busy}
                    onPress={() => {
                      advance(next.status).catch(() => undefined);
                    }}
                  />
                )
              ) : null}
              {escalation.status !== 'RESOLVED' ? (
                <View testID="escalation-action-form" style={styles.actionForm}>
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
                    variant="secondary"
                    testID="escalation-action-save"
                    disabled={busy || !details.trim()}
                    onPress={() => {
                      saveAction().catch(() => undefined);
                    }}
                  />
                </View>
              ) : null}
            </>
          ) : null}
        </>
      )}
    </ScrollView>
  );
}

/**
 * Read-only FCO cross-vertical task detail: shows task metadata, creator,
 * approval state, aggregate work-status counts, state history and any linked
 * escalation, with zero volunteer names or sub-AH contacts.
 */
export function CoordinationTaskDetailScreen({
  api,
  taskId,
  getToken,
  onBack,
  onOpenEscalation,
}: {
  api: CoordinationApi;
  taskId: number;
  getToken: GetToken;
  onBack: () => void;
  onOpenEscalation?: (escalationId: number) => void;
}) {
  const [task, setTask] = useState<CoordinationTaskDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await requireToken(getToken);
      const response = await api.taskDetail(token, taskId);
      setTask(response.task);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, taskId]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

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
          <Text style={styles.heading}>Cross-vertical task</Text>
          <Text testID="coordination-task-description" style={styles.title}>
            {task.description}
          </Text>
          <Text testID="coordination-task-verticals" style={styles.meta}>
            {task.source_vertical_name} → {task.responsible_vertical_name}
          </Text>
          <Text testID="coordination-task-creator" style={styles.meta}>
            Created by {task.creator.name} ({task.creator.role})
          </Text>
          <Text testID="coordination-task-approval" style={styles.meta}>
            {task.approval_state === 'NOT_REQUIRED'
              ? 'Approval not required'
              : `Approval: ${task.approval_state}`}
          </Text>
          {task.approval_request?.decision_message ? (
            <Text style={styles.meta}>
              Decision note: {task.approval_request.decision_message}
            </Text>
          ) : null}
          <Text style={styles.section}>Work-status counts</Text>
          <Text testID="coordination-task-counts" style={styles.meta}>
            Accepted {task.work_status_counts.accepted} · Not started{' '}
            {task.work_status_counts.not_started} · In progress{' '}
            {task.work_status_counts.in_progress} · Completed{' '}
            {task.work_status_counts.completed}
          </Text>
          {task.escalation ? (
            <View style={styles.row}>
              <Text style={styles.section}>Linked escalation</Text>
              <Text style={styles.title}>{task.escalation.title}</Text>
              <StatusChip
                kind={escalationStatusKind(task.escalation.status)}
                testID="coordination-task-escalation-status"
              />
              {onOpenEscalation ? (
                <Button
                  variant="secondary"
                  label="Open escalation"
                  testID="coordination-task-open-escalation"
                  onPress={() => onOpenEscalation(task.escalation!.id)}
                />
              ) : null}
            </View>
          ) : null}
          <Text style={styles.section}>State history</Text>
          {task.state_history.length === 0 ? (
            <Text style={styles.meta}>No state changes yet.</Text>
          ) : (
            task.state_history.map((entry) => (
              <View key={entry.id} style={styles.row}>
                <Text style={styles.meta}>
                  {entry.field_name}: {entry.old_value ?? '—'} →{' '}
                  {entry.new_value ?? '—'}
                </Text>
                <Text style={styles.meta}>{entry.changed_at}</Text>
              </View>
            ))
          )}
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
  legend: {
    fontSize: 12,
    color: '#4b5563',
    marginBottom: 8,
  },
  stale: {
    fontSize: 12,
    fontWeight: '700',
    color: '#b45309',
    marginTop: 2,
  },
  rowHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    gap: 8,
  },
  chipWrap: {
    marginTop: 4,
    marginBottom: 2,
  },
  detailStatusRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginTop: 6,
  },
  steps: {
    marginTop: 12,
    marginBottom: 12,
    gap: 8,
  },
  step: {
    borderLeftWidth: 3,
    borderLeftColor: '#e5e7eb',
    paddingLeft: 10,
    paddingVertical: 4,
  },
  stepCurrent: {
    borderLeftColor: '#1d4ed8',
    backgroundColor: '#eff6ff',
    borderRadius: 8,
  },
  stepCompleted: {
    borderLeftColor: '#166534',
  },
  stepLabel: {
    fontSize: 14,
    fontWeight: '600',
    color: '#4b5563',
  },
  stepLabelCurrent: {
    color: '#1d4ed8',
    fontWeight: '700',
  },
  stepMeaning: {
    fontSize: 12,
    color: '#6b7280',
    marginTop: 2,
  },
  row: {
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: '#e5e7eb',
  },
  actionForm: {
    marginTop: 12,
    gap: 8,
  },
  timeline: {
    marginTop: 4,
  },
  timelineItem: {
    flexDirection: 'row',
    gap: 8,
    paddingVertical: 6,
  },
  timelineDot: {
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: '#1d4ed8',
    marginTop: 5,
  },
  timelineBody: {
    flex: 1,
  },
  timelineTitle: {
    fontSize: 13,
    fontWeight: '600',
    color: '#111827',
  },
  timelineMeta: {
    fontSize: 12,
    color: '#4b5563',
    marginTop: 1,
  },
  input: {
    borderWidth: 1,
    borderColor: '#d1d5db',
    borderRadius: 8,
    padding: 10,
    color: '#111827',
  },
});
