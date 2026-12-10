import React, { useCallback, useEffect, useState } from 'react';
import {
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { TaskProgress } from '../api/contract';
import { ApiError } from '../api/errors';
import { DashboardApi } from '../dashboard/dashboardApi';
import { FIRST_50_LIMIT_MESSAGE } from './messages';
import { ScreenState } from './ScreenState';

export interface AhCreatedTasksScreenProps {
  api: DashboardApi;
  getToken: () => Promise<string | null>;
  onSelectTask: (taskId: number) => void;
}

export function AhCreatedTasksScreen({
  api,
  getToken,
  onSelectTask,
}: AhCreatedTasksScreenProps) {
  const [items, setItems] = useState<TaskProgress[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(
    async (isRefresh = false) => {
      if (isRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setError(null);
      try {
        const token = await getToken();
        if (!token) {
          throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
        }
        const res = await api.ah(token);
        setItems(res.created_tasks);
        setHasMore(res.has_more.created_tasks);
      } catch (err) {
        setError(err);
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [api, getToken],
  );

  useEffect(() => {
    load(false).catch(() => undefined);
  }, [load]);

  if (loading && items.length === 0) {
    return <ScreenState status="loading" />;
  }

  if (error && items.length === 0) {
    return (
      <ScreenState
        status="error"
        error={error}
        onRetry={() => {
          load(false).catch(() => undefined);
        }}
      />
    );
  }

  if (items.length === 0) {
    return <ScreenState status="empty" emptyMessage="No created tasks yet." />;
  }

  return (
    <View style={styles.container}>
      {hasMore ? (
        <Text testID="list-limit-note" style={styles.limitNote}>
          {FIRST_50_LIMIT_MESSAGE}
        </Text>
      ) : null}
      <FlatList
        testID="created-tasks-list"
        data={items}
        keyExtractor={(item) => String(item.task.id)}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => {
              load(true).catch(() => undefined);
            }}
          />
        }
        renderItem={({ item }) => (
          <Pressable
            testID={`created-task-row-${item.task.id}`}
            accessibilityRole="button"
            onPress={() => onSelectTask(item.task.id)}
            style={styles.row}
          >
            <Text style={styles.title}>{item.task.description}</Text>
            <Text style={styles.meta}>
              Accepted {item.task.accepted_count} · Completed{' '}
              {item.task.completed_count} · {item.task.cancellation}
            </Text>
          </Pressable>
        )}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#ffffff',
  },
  limitNote: {
    color: '#92400e',
    backgroundColor: '#fef3c7',
    paddingHorizontal: 12,
    paddingVertical: 8,
    fontSize: 13,
  },
  row: {
    padding: 16,
    borderBottomWidth: 1,
    borderBottomColor: '#e5e7eb',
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
  },
});
