import React, { useCallback, useEffect, useState } from 'react';
import { FlatList, Pressable, StyleSheet, Text, View } from 'react-native';
import { PersonTaskItem } from '../api/contract';
import { ApiError } from '../api/errors';
import { TeamApi } from '../teamApi';
import { ScreenState } from './ScreenState';

export interface TeamPersonTasksScreenProps {
  api: TeamApi;
  getToken: () => Promise<string | null>;
  personId: number;
  personName: string;
  onBack: () => void;
}

/**
 * CR3: a read-only view of one person's current tasks.
 *
 * The backend decides the team scope and returns only description, status,
 * vertical, task state and assignment status. This screen renders exactly that
 * allow-list and never invents contact details or editable controls.
 */
export function TeamPersonTasksScreen({
  api,
  getToken,
  personId,
  personName,
  onBack,
}: TeamPersonTasksScreenProps) {
  const [tasks, setTasks] = useState<PersonTaskItem[]>([]);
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
      const response = await api.tasks(token, personId);
      setTasks(response.tasks);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, personId]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  return (
    <View style={styles.container}>
      <Pressable accessibilityRole="button" onPress={onBack}>
        <Text style={styles.back}>‹ Back to team</Text>
      </Pressable>
      <Text style={styles.heading}>{personName}’s current tasks</Text>
      {loading ? (
        <ScreenState status="loading" />
      ) : error ? (
        <ScreenState
          status="error"
          error={error}
          onRetry={() => {
            load().catch(() => undefined);
          }}
        />
      ) : tasks.length === 0 ? (
        <ScreenState status="empty" emptyMessage="No current tasks." />
      ) : (
        <FlatList
          testID="person-tasks-list"
          data={tasks}
          keyExtractor={(item) => String(item.id)}
          renderItem={({ item }) => (
            <View testID={`person-task-row-${item.id}`} style={styles.row}>
              <Text style={styles.title}>{item.description}</Text>
              <Text style={styles.meta}>Status: {item.status}</Text>
              <Text style={styles.meta}>Vertical: {item.vertical.name}</Text>
              <Text style={styles.meta}>Task: {item.task_state}</Text>
              <Text style={styles.meta}>Assignment: {item.assignment_status}</Text>
            </View>
          )}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#ffffff',
    padding: 16,
  },
  back: {
    color: '#1d4ed8',
    marginBottom: 12,
    fontSize: 16,
  },
  heading: {
    fontSize: 20,
    fontWeight: '700',
    marginBottom: 12,
    color: '#111827',
  },
  row: {
    paddingVertical: 12,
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
    marginTop: 2,
  },
});
