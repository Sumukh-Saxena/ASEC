import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, TextInput } from 'react-native';
import { newIdempotencyKey } from '../api/client';
import { ApprovalRequest, Person } from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { StatusChip } from '../components/StatusChip';
import { CoordinationApi } from '../coordination/coordinationApi';
import { DashboardApi } from '../dashboard/dashboardApi';
import { approvalStatusKind } from '../theme/status';
import { ageSecondsFromIso, formatElapsed } from '../utils/time';
import { EscalationPanel } from './EscalationPanel';
import { messageForApiError } from './messages';
import { ScreenState } from './ScreenState';

export interface ApprovalDetailScreenProps {
  requestId: number;
  api: DashboardApi;
  getToken: () => Promise<string | null>;
  me?: Person | null;
  coordinationApi?: CoordinationApi;
  onDecisionSaved?: (changed: boolean) => void;
  onOpenHeadsContacts?: (verticalIds: number[]) => void;
}

export function ApprovalDetailScreen({
  requestId,
  api,
  getToken,
  me = null,
  coordinationApi,
  onDecisionSaved,
  onOpenHeadsContacts,
}: ApprovalDetailScreenProps) {
  const [approval, setApproval] = useState<ApprovalRequest | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState('');
  const [confirmingDeny, setConfirmingDeny] = useState(false);
  const [busy, setBusy] = useState(false);
  const [decisionError, setDecisionError] = useState<string | null>(null);
  const [nudgeMessage, setNudgeMessage] = useState<string | null>(null);
  const decisionInFlightRef = useRef(false);
  const decisionKeyRef = useRef<{ signature: string; key: string } | null>(null);
  const nudgeInFlightRef = useRef(false);
  const nudgeKeyRef = useRef<{ signature: string; key: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const response = await api.approval(token, requestId);
      setApproval(response.approval);
      if (response.approval.decision !== null) {
        setMessage(response.approval.decision_message ?? '');
      }
    } catch (cause) {
      setError(cause);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, requestId]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  const decide = async (decision: 'APPROVED' | 'DENIED') => {
    if (
      decisionInFlightRef.current ||
      nudgeInFlightRef.current ||
      approval?.decision !== null
    ) {
      return;
    }
    decisionInFlightRef.current = true;
    setBusy(true);
    setDecisionError(null);
    const trimmed = message.trim();
    const body = {
      decision,
      ...(trimmed ? { message: trimmed } : {}),
    };
    const signature = JSON.stringify(body);
    if (decisionKeyRef.current?.signature !== signature) {
      decisionKeyRef.current = { signature, key: newIdempotencyKey() };
    }
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const result = await api.decideApproval(
        token,
        requestId,
        body,
        decisionKeyRef.current.key,
      );
      decisionKeyRef.current = null;
      setConfirmingDeny(false);
      onDecisionSaved?.(result.changed);
      await load();
    } catch (cause) {
      setDecisionError(messageForApiError(cause));
    } finally {
      decisionInFlightRef.current = false;
      setBusy(false);
    }
  };

  if (loading && approval === null) {
    return <ScreenState status="loading" />;
  }
  if (error && approval === null) {
    return (
      <ScreenState
        status="error"
        error={error}
        onRetry={() => load().catch(() => undefined)}
      />
    );
  }
  if (!approval) {
    return <ScreenState status="empty" emptyMessage="Approval not found." />;
  }

  const decided = approval.decision !== null;
  const canDecide = approval.can_decide ??
    (me?.role.trim().toLowerCase() !== 'fco' || Boolean(approval.escalation));
  const ageSeconds =
    approval.elapsed_seconds ?? ageSecondsFromIso(approval.created_at);
  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>{approval.task_description}</Text>
      <StatusChip
        kind={approvalStatusKind(approval.decision, approval.stale)}
        testID="approval-status"
      />
      <Text style={styles.detail}>Requested by {approval.requester_name}</Text>
      <Text style={styles.detail}>
        {approval.source_vertical_name} → {approval.responsible_vertical_name}
      </Text>
      <Text testID="approval-age" style={styles.detail}>
        Age {formatElapsed(ageSeconds)}
      </Text>
      {approval.request_message ? (
        <Text style={styles.note}>{approval.request_message}</Text>
      ) : null}
      {decided && approval.decision_message ? (
        <Text style={styles.note}>{approval.decision_message}</Text>
      ) : null}

      <EscalationPanel
        me={me}
        coordinationApi={coordinationApi}
        itemType="APPROVAL_REQUEST"
        itemId={approval.request_id}
        crossVertical={
          approval.task_type === 'CROSS_VERTICAL' &&
          approval.source_vertical_id !== approval.responsible_vertical_id
        }
        live={!decided || approval.decision === 'DENIED'}
        escalation={approval.escalation}
        getToken={getToken}
        onChanged={load}
      />
      {onOpenHeadsContacts ? (
        <Button
          variant="secondary"
          label="Involved Heads' contacts"
          testID="approval-heads-contacts"
          onPress={() =>
            onOpenHeadsContacts([
              approval.source_vertical_id,
              approval.responsible_vertical_id,
            ])
          }
        />
      ) : null}
      {coordinationApi &&
      me?.role.trim().toLowerCase() === 'fco' &&
      !decided ? (
        <>
          <Button
            variant="secondary"
            label="Send nudge"
            testID="approval-nudge"
            disabled={busy}
            onPress={() => {
              (async () => {
                if (
                  nudgeInFlightRef.current ||
                  decisionInFlightRef.current
                ) {
                  return;
                }
                const body = {
                  item_type: 'APPROVAL_REQUEST' as const,
                  item_id: approval.request_id,
                };
                const signature = JSON.stringify(body);
                if (nudgeKeyRef.current?.signature !== signature) {
                  nudgeKeyRef.current = {
                    signature,
                    key: newIdempotencyKey(),
                  };
                }
                nudgeInFlightRef.current = true;
                setBusy(true);
                setNudgeMessage(null);
                try {
                  const token = await getToken();
                  if (!token) return;
                  const result = await coordinationApi.nudge(
                    token,
                    body,
                    nudgeKeyRef.current.key,
                  );
                  nudgeKeyRef.current = null;
                  setNudgeMessage(
                    `Nudged ${result.notified}, skipped ${result.skipped_person_ids.length}`,
                  );
                } catch (caught) {
                  setNudgeMessage(
                    caught instanceof ApiError && caught.code
                      ? caught.code
                      : 'Could not send the nudge.',
                  );
                } finally {
                  nudgeInFlightRef.current = false;
                  setBusy(false);
                }
              })().catch(() => undefined);
            }}
          />
          {nudgeMessage ? <Text style={styles.detail}>{nudgeMessage}</Text> : null}
        </>
      ) : null}

      {!decided && canDecide ? (
        <>
          <Text style={styles.label}>Optional message</Text>
          <TextInput
            testID="approval-message"
            accessibilityLabel="Optional message"
            value={message}
            onChangeText={setMessage}
            style={styles.input}
            multiline
          />
          {decisionError ? <Text style={styles.error}>{decisionError}</Text> : null}
          <Button
            testID="approval-approve"
            label="Approve"
            loading={busy && !confirmingDeny}
            disabled={busy}
            onPress={() => decide('APPROVED').catch(() => undefined)}
          />
          {!confirmingDeny ? (
            <Button
              testID="approval-deny"
              label="Deny"
              variant="destructive"
              disabled={busy}
              onPress={() => setConfirmingDeny(true)}
            />
          ) : (
            <>
              <Text style={styles.confirmText}>Deny this request?</Text>
              <Button
                label="Confirm deny"
                variant="destructive"
                loading={busy}
                onPress={() => decide('DENIED').catch(() => undefined)}
              />
              <Button
                label="Cancel"
                variant="secondary"
                disabled={busy}
                onPress={() => setConfirmingDeny(false)}
              />
            </>
          )}
        </>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 10, backgroundColor: '#ffffff', flexGrow: 1 },
  title: { color: '#111827', fontSize: 22, fontWeight: '700' },
  detail: { color: '#4b5563', fontSize: 14 },
  note: { color: '#374151', fontSize: 15, marginTop: 4 },
  label: { color: '#374151', fontSize: 13, fontWeight: '600', marginTop: 12 },
  input: { borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, padding: 12, minHeight: 72 },
  confirmText: { color: '#991b1b', fontWeight: '600' },
  error: { color: '#b91c1c' },
});
