import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text } from 'react-native';
import { TaskProgress } from '../api/contract';
import { ApiError } from '../api/errors';
import { DashboardApi } from '../dashboard/dashboardApi';
import { ScreenState } from './ScreenState';

export interface HeadOverviewScreenProps {
  api: DashboardApi;
  getToken: () => Promise<string | null>;
  onSelectTask: (taskId: number) => void;
}

export function HeadOverviewScreen({
  api,
  getToken,
  onSelectTask,
}: HeadOverviewScreenProps) {
  const [items, setItems] = useState<TaskProgress[]>([]);
  const [crossVerticalTasks, setCrossVerticalTasks] = useState<TaskProgress['task'][]>([]);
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
      const response = await api.head(token);
      setItems(response.tasks);
      setCrossVerticalTasks(response.cross_vertical_tasks);
    } catch (cause) {
      setError(cause);
    } finally {
      setLoading(false);
    }
  }, [api, getToken]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  if (loading && items.length === 0 && crossVerticalTasks.length === 0) {
    return <ScreenState status="loading" />;
  }
  if (error && items.length === 0 && crossVerticalTasks.length === 0) {
    return (
      <ScreenState
        status="error"
        error={error}
        onRetry={() => load().catch(() => undefined)}
      />
    );
  }
  if (items.length === 0 && crossVerticalTasks.length === 0) {
    return <ScreenState status="empty" emptyMessage="No tasks for this vertical." />;
  }

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Vertical overview</Text>
      {items.map((item) => (
        <Pressable
          key={item.task.id}
          testID={`head-task-${item.task.id}`}
          accessibilityRole="button"
          onPress={() => onSelectTask(item.task.id)}
          style={styles.row}
        >
          <Text style={styles.title}>{item.task.description}</Text>
          <Text style={styles.detail}>
            {item.assignees.filter((entry) => entry.work_status === 'IN_PROGRESS').length} in progress ·{' '}
            {item.task.completed_count} completed
          </Text>
        </Pressable>
      ))}
      <Text style={styles.heading}>Cross-vertical tasks</Text>
      {crossVerticalTasks.map((item) => (
        <Pressable
          key={item.id}
          testID={`head-cross-task-${item.id}`}
          accessibilityRole="button"
          onPress={() => onSelectTask(item.id)}
          style={styles.row}
        >
          <Text style={styles.title}>{item.description}</Text>
          <Text style={styles.detail}>
            Vertical {item.source_vertical_id} → Vertical {item.responsible_vertical_id}
          </Text>
        </Pressable>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 10, backgroundColor: '#ffffff', flexGrow: 1 },
  heading: { color: '#111827', fontSize: 18, fontWeight: '700', marginTop: 8 },
  row: { borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, padding: 14 },
  title: { color: '#111827', fontSize: 16, fontWeight: '600' },
  detail: { color: '#4b5563', fontSize: 13, marginTop: 6 },
});
