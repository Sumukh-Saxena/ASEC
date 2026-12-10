import React, { useCallback, useEffect, useState } from 'react';
import {
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { TaskItem } from '../api/contract';
import { ApiError } from '../api/errors';
import { DashboardApi } from '../dashboard/dashboardApi';
import {
  FIRST_50_LIMIT_MESSAGE,
  NO_MY_TASKS_MESSAGE,
  NO_OPEN_TASKS_MESSAGE,
} from './messages';
import { ScreenState } from './ScreenState';

export interface VolunteerTasksScreenProps {
  mode: 'myTasks' | 'openTasks';
  api: DashboardApi;
  getToken: () => Promise<string | null>;
  onSelectTask: (taskId: number) => void;
}

export function VolunteerTasksScreen({
  mode,
  api,
  getToken,
  onSelectTask,
}: VolunteerTasksScreenProps) {
  const [tasks, setTasks] = useState<TaskItem[]>([]);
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
        const res = await api.volunteer(token);
        setTasks(mode === 'myTasks' ? res.tasks : res.open_tasks);
        setHasMore(
          mode === 'myTasks' ? res.has_more.tasks : res.has_more.open_tasks,
        );
      } catch (err) {
        setError(err);
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [api, getToken, mode],
  );

  useEffect(() => {
    load(false).catch(() => undefined);
  }, [load]);

  if (loading && tasks.length === 0) {
    return <ScreenState status="loading" />;
  }

  if (error && tasks.length === 0) {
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

  if (tasks.length === 0) {
    return (
      <ScreenState
        status="empty"
        emptyMessage={
          mode === 'myTasks' ? NO_MY_TASKS_MESSAGE : NO_OPEN_TASKS_MESSAGE
        }
      />
    );
  }

  return (
    <View style={styles.container}>
      {hasMore ? (
        <Text testID="list-limit-note" style={styles.limitNote}>
          {FIRST_50_LIMIT_MESSAGE}
        </Text>
      ) : null}
      <FlatList
        testID="volunteer-tasks-list"
        data={tasks}
        keyExtractor={(item) => String(item.id)}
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
            testID={`task-row-${item.id}`}
            accessibilityRole="button"
            onPress={() => onSelectTask(item.id)}
            style={styles.row}
          >
            <Text style={styles.title}>{item.description}</Text>
            <Text style={styles.meta}>
              {item.my_assignment
                ? `${item.my_assignment.agreement} · ${item.my_assignment.work_status}`
                : `${item.assignment_mode} · Accepted ${item.accepted_count}`}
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
