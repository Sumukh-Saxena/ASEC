import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { ApprovalRequest } from '../api/contract';
import { ApiError } from '../api/errors';
import { StatusChip } from '../components/StatusChip';
import { DashboardApi } from '../dashboard/dashboardApi';
import { approvalStatusKind } from '../theme/status';
import { ageSecondsFromIso, formatElapsed } from '../utils/time';
import { ScreenState } from './ScreenState';

export interface ApprovalsScreenProps {
  api: DashboardApi;
  getToken: () => Promise<string | null>;
  onSelectApproval: (requestId: number) => void;
}

export function ApprovalsScreen({
  api,
  getToken,
  onSelectApproval,
}: ApprovalsScreenProps) {
  const [items, setItems] = useState<ApprovalRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const response = await api.approvals(token);
      const ordered = [...response.approvals].sort((left, right) => {
        const leftStale = left.decision === null && left.stale === true;
        const rightStale = right.decision === null && right.stale === true;
        if (leftStale !== rightStale) {
          return leftStale ? -1 : 1;
        }
        if (left.decision === null && right.decision !== null) return -1;
        if (left.decision !== null && right.decision === null) return 1;
        const byCreated = left.created_at.localeCompare(right.created_at);
        if (byCreated !== 0) return byCreated;
        return left.request_id - right.request_id;
      });
      setItems(ordered);
    } catch (cause) {
      setError(cause);
    } finally {
      setLoading(false);
    }
  }, [api, getToken]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  if (loading && items.length === 0) {
    return <ScreenState status="loading" />;
  }
  if (error && items.length === 0) {
    return (
      <ScreenState
        status="error"
        error={error}
        onRetry={() => load().catch(() => undefined)}
      />
    );
  }
  if (items.length === 0) {
    return <ScreenState status="empty" emptyMessage="No pending approvals." />;
  }

  return (
    <ScrollView contentContainerStyle={styles.container}>
      {items.map((item) => {
        const ageSeconds =
          item.elapsed_seconds ?? ageSecondsFromIso(item.created_at);
        return (
          <Pressable
            key={item.request_id}
            testID={`approval-row-${item.request_id}`}
            accessibilityRole="button"
            onPress={() => onSelectApproval(item.request_id)}
            style={styles.row}
          >
            <View style={styles.header}>
              <Text style={styles.title}>{item.task_description}</Text>
              <StatusChip
                kind={approvalStatusKind(item.decision, item.stale)}
                testID={`approval-status-${item.request_id}`}
              />
            </View>
            <Text style={styles.detail}>
              Requested by {item.requester_name}
            </Text>
            <Text style={styles.detail}>
              {item.source_vertical_name} → {item.responsible_vertical_name}
            </Text>
            <Text
              testID={`approval-age-${item.request_id}`}
              style={styles.detail}
            >
              Age {formatElapsed(ageSeconds)}
            </Text>
          </Pressable>
        );
      })}
      {error ? <Text style={styles.errorText}>Could not refresh approvals.</Text> : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 10, backgroundColor: '#ffffff', flexGrow: 1 },
  row: { borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, padding: 14 },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 },
  title: { flex: 1, color: '#111827', fontSize: 16, fontWeight: '600' },
  detail: { color: '#4b5563', fontSize: 13, marginTop: 6 },
  errorText: { color: '#b91c1c', marginTop: 8 },
});
