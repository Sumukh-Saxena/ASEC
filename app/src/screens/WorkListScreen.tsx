import React, { useCallback, useState } from 'react';
import { useFocusEffect } from '@react-navigation/native';
import { FlatList, Pressable, StyleSheet, Text, View } from 'react-native';
import { TaskItem, TaskScope, TasksResponse } from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { TasksApi } from '../tasks/tasksApi';
import { colors, spacing } from '../theme/tokens';
import { ScreenState } from './ScreenState';

export function WorkListScreen({ api, getToken, scope, onSelect }: {
  api: TasksApi;
  getToken: () => Promise<string | null>;
  scope: TaskScope;
  onSelect: (id: number) => void;
}) {
  const [page, setPage] = useState<TasksResponse | null>(null);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      setPage(await api.list(token, { scope, offset }));
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, scope, offset]);

  useFocusEffect(useCallback(() => { load().catch(() => undefined); }, [load]));

  function status(task: TaskItem): string {
    if (task.cancellation === 'CANCELLED') return 'Cancelled';
    if (task.approval_state === 'PENDING') return 'Awaiting approval';
    if (task.approval_state === 'DENIED') return 'Approval denied';
    if (scope === 'assigned') {
      return task.my_assignment
        ? `${task.my_assignment.agreement} · ${task.my_assignment.work_status}`
        : 'Delegated assignment';
    }
    return `${task.completed_count} completed · ${task.accepted_count} accepted`;
  }

  if (error) return <ScreenState status="error" error={error} onRetry={load} />;
  if (!page) return <ScreenState status="loading" />;

  return (
    <FlatList
      contentContainerStyle={styles.list}
      data={page.tasks}
      keyExtractor={(task) => String(task.id)}
      refreshing={loading}
      onRefresh={load}
      renderItem={({ item }) => (
        <Pressable style={styles.row} accessibilityRole="button" onPress={() => onSelect(item.id)}>
          <Text style={styles.title}>{item.description}</Text>
          <Text style={styles.status}>{status(item)}</Text>
        </Pressable>
      )}
      ListEmptyComponent={<Text style={styles.status}>No tasks on this page.</Text>}
      ListFooterComponent={(
        <View style={styles.footer}>
          {offset > 0 ? <Button label="Previous page" variant="secondary" disabled={loading} onPress={() => setOffset(Math.max(0, offset - page.limit))} /> : null}
          {page.tasks.length === page.limit ? <Button label="Next page" variant="secondary" disabled={loading} onPress={() => setOffset(offset + page.limit)} /> : null}
        </View>
      )}
    />
  );
}

const styles = StyleSheet.create({
  list: { padding: spacing['3xl'], flexGrow: 1, backgroundColor: colors.surface },
  row: { borderBottomWidth: 1, borderColor: colors.borderLight, paddingVertical: spacing['3xl'] },
  title: { color: colors.textPrimary, fontWeight: '700', fontSize: 16 },
  status: { color: colors.textMuted, marginTop: spacing.xs },
  footer: { flexDirection: 'row', gap: spacing.md, paddingTop: spacing.xl },
});
