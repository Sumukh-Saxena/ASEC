import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
} from 'react-native';
import { newIdempotencyKey } from '../api/client';
import { ApprovalRequest, Person } from '../api/contract';
import { ApiError } from '../api/errors';
import { CoordinationApi } from '../coordination/coordinationApi';
import { DashboardApi } from '../dashboard/dashboardApi';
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
}

export function ApprovalDetailScreen({
  requestId,
  api,
  getToken,
  me = null,
  coordinationApi,
  onDecisionSaved,
}: ApprovalDetailScreenProps) {
  const [approval, setApproval] = useState<ApprovalRequest | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState('');
  const [confirmingDeny, setConfirmingDeny] = useState(false);
  const [busy, setBusy] = useState(false);
  const [decisionError, setDecisionError] = useState<string | null>(null);
  const decisionInFlightRef = useRef(false);
  const decisionKeyRef = useRef<{ signature: string; key: string } | null>(null);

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
    if (decisionInFlightRef.current || approval?.decision !== null) {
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
  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>{approval.task_description}</Text>
      <Text style={styles.status}>{decided ? approval.decision : 'Pending'}</Text>
      <Text style={styles.detail}>
        {approval.source_vertical_name} → {approval.responsible_vertical_name}
      </Text>
      <Text style={styles.detail}>Requested by {approval.requester_name}</Text>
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
        live={!decided}
        escalation={approval.escalation}
        getToken={getToken}
        onChanged={load}
      />

      {!decided ? (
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
          <Pressable
            testID="approval-approve"
            accessibilityRole="button"
            disabled={busy}
            onPress={() => decide('APPROVED').catch(() => undefined)}
            style={[styles.primaryButton, busy ? styles.disabled : null]}
          >
            {busy && !confirmingDeny ? (
              <ActivityIndicator color="#ffffff" />
            ) : (
              <Text style={styles.primaryText}>Approve</Text>
            )}
          </Pressable>
          {!confirmingDeny ? (
            <Pressable
              testID="approval-deny"
              accessibilityRole="button"
              disabled={busy}
              onPress={() => setConfirmingDeny(true)}
              style={styles.dangerButton}
            >
              <Text style={styles.dangerText}>Deny</Text>
            </Pressable>
          ) : (
            <>
              <Text style={styles.confirmText}>Deny this request?</Text>
              <Pressable
                accessibilityRole="button"
                disabled={busy}
                onPress={() => decide('DENIED').catch(() => undefined)}
                style={[styles.dangerButton, busy ? styles.disabled : null]}
              >
                {busy ? (
                  <ActivityIndicator color="#ffffff" />
                ) : (
                  <Text style={styles.dangerText}>Confirm deny</Text>
                )}
              </Pressable>
              <Pressable
                accessibilityRole="button"
                disabled={busy}
                onPress={() => setConfirmingDeny(false)}
                style={styles.cancelButton}
              >
                <Text style={styles.cancelText}>Cancel</Text>
              </Pressable>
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
  status: { color: '#374151', fontSize: 15, fontWeight: '700' },
  detail: { color: '#4b5563', fontSize: 14 },
  note: { color: '#374151', fontSize: 15, marginTop: 4 },
  label: { color: '#374151', fontSize: 13, fontWeight: '600', marginTop: 12 },
  input: { borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, padding: 12, minHeight: 72 },
  primaryButton: { backgroundColor: '#166534', borderRadius: 8, padding: 12, alignItems: 'center', marginTop: 8 },
  primaryText: { color: '#ffffff', fontWeight: '700' },
  dangerButton: { backgroundColor: '#b91c1c', borderRadius: 8, padding: 12, alignItems: 'center' },
  dangerText: { color: '#ffffff', fontWeight: '700' },
  confirmText: { color: '#991b1b', fontWeight: '600' },
  cancelButton: { padding: 10, alignItems: 'center' },
  cancelText: { color: '#374151', fontWeight: '600' },
  disabled: { opacity: 0.55 },
  error: { color: '#b91c1c' },
});
