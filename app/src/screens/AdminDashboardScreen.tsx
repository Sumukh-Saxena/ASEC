import React, { useCallback, useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Text } from 'react-native';
import { AdminDashboardResponse } from '../api/contract';
import { ApiError } from '../api/errors';
import { DashboardApi } from '../dashboard/dashboardApi';
import { ScreenState } from './ScreenState';

export interface AdminDashboardScreenProps {
  api: DashboardApi;
  getToken: () => Promise<string | null>;
}

/**
 * FR-UI-05: read-only Admin dashboard. The screen displays the server's
 * counts and current switch states only; it has no pause/resume or export
 * actions.
 */
export function AdminDashboardScreen({
  api,
  getToken,
}: AdminDashboardScreenProps) {
  const [dashboard, setDashboard] = useState<AdminDashboardResponse | null>(
    null,
  );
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
      setDashboard(await api.admin(token));
    } catch (cause) {
      setError(cause);
    } finally {
      setLoading(false);
    }
  }, [api, getToken]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  if (loading && !dashboard) {
    return <ScreenState status="loading" />;
  }
  if (error && !dashboard) {
    return (
      <ScreenState
        status="error"
        error={error}
        onRetry={() => load().catch(() => undefined)}
      />
    );
  }
  if (!dashboard) {
    return <ScreenState status="loading" />;
  }

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Admin dashboard</Text>

      <Text style={styles.section}>Messages</Text>
      <Text style={styles.row}>Messages total: {dashboard.messages.total}</Text>
      <Text style={styles.row}>
        Messages last 24h: {dashboard.messages.last_24h}
      </Text>
      <Text style={styles.row}>
        Unknown sender messages last 24h:{' '}
        {dashboard.messages.unknown_sender_last_24h}
      </Text>

      <Text style={styles.section}>Buckets</Text>
      {Object.entries(dashboard.buckets).map(([state, count]) => (
        <Text key={state} style={styles.row}>
          Bucket {state}: {count}
        </Text>
      ))}

      <Text style={styles.section}>Relevance</Text>
      <Text style={styles.row}>
        Relevant messages: {dashboard.relevance.relevant}
      </Text>
      <Text style={styles.row}>
        Irrelevant messages: {dashboard.relevance.irrelevant}
      </Text>
      <Text style={styles.row}>
        Failed relevance checks: {dashboard.relevance.failed}
      </Text>
      <Text style={styles.row}>
        Unclassified messages: {dashboard.relevance.unclassified}
      </Text>

      <Text style={styles.section}>Proposals</Text>
      <Text style={styles.row}>
        Proposals pending review: {dashboard.proposals.pending_review}
      </Text>
      <Text style={styles.row}>
        Proposals accepted: {dashboard.proposals.accepted}
      </Text>
      <Text style={styles.row}>
        Proposals rejected: {dashboard.proposals.rejected}
      </Text>

      <Text style={styles.section}>Tasks</Text>
      <Text style={styles.row}>Tasks total: {dashboard.tasks.total}</Text>
      {Object.entries(dashboard.tasks.by_status).map(([status, count]) => (
        <Text key={status} style={styles.row}>
          Task status {status}: {count}
        </Text>
      ))}
      {dashboard.tasks.by_vertical.map((vertical) => (
        <React.Fragment key={vertical.vertical_id}>
          <Text style={styles.row}>
            Vertical {vertical.vertical_id} tasks total: {vertical.total}
          </Text>
          {Object.entries(vertical.by_status).map(([status, count]) => (
            <Text
              key={`${vertical.vertical_id}-${status}`}
              style={styles.row}
            >
              Vertical {vertical.vertical_id} status {status}: {count}
            </Text>
          ))}
        </React.Fragment>
      ))}

      <Text style={styles.section}>Notifications</Text>
      <Text style={styles.row}>
        Notifications pending: {dashboard.notifications.pending}
      </Text>
      <Text style={styles.row}>
        Notifications delivered: {dashboard.notifications.delivered}
      </Text>
      <Text style={styles.row}>
        Notifications retrying: {dashboard.notifications.retrying}
      </Text>
      <Text style={styles.row}>
        Notifications exhausted: {dashboard.notifications.exhausted}
      </Text>
      <Text style={styles.row}>
        Notifications without endpoint: {dashboard.notifications.no_endpoint}
      </Text>

      <Text style={styles.section}>Backlog</Text>
      <Text style={styles.row}>
        Unprocessed buckets: {dashboard.backlog.unprocessed_buckets}
      </Text>
      <Text style={styles.row}>
        Oldest bucket age:{' '}
        {dashboard.backlog.oldest_age_seconds === null
          ? 'none'
          : `${dashboard.backlog.oldest_age_seconds} seconds`}
      </Text>

      <Text style={styles.section}>Sign-in codes</Text>
      <Text style={styles.row}>
        Failed sign-in codes last 24h: {dashboard.otp.failed_last_24h}
      </Text>

      <Text style={styles.section}>System</Text>
      <Text style={styles.row}>
        Processing: {dashboard.system.processing_paused ? 'paused' : 'active'}
      </Text>
      <Text style={styles.row}>
        Delivery: {dashboard.system.delivery_paused ? 'paused' : 'active'}
      </Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    padding: 20,
    gap: 6,
    backgroundColor: '#ffffff',
    flexGrow: 1,
  },
  heading: {
    fontSize: 22,
    fontWeight: '700',
    color: '#111827',
    marginBottom: 8,
  },
  section: {
    marginTop: 14,
    fontSize: 15,
    fontWeight: '700',
    color: '#111827',
  },
  row: {
    fontSize: 14,
    color: '#374151',
  },
});
