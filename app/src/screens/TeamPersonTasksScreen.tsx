import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { PersonTaskItem, TeamMember } from '../api/contract';
import { ApiError } from '../api/errors';
import { PersonCall } from '../components/PersonCall';
import { TeamApi } from '../teamApi';
import { ScreenState } from './ScreenState';

export interface TeamPersonTasksScreenProps {
  api: TeamApi;
  getToken: () => Promise<string | null>;
  person: TeamMember;
  verticalId?: number;
  verticalName?: string;
  onOpenMember: (member: TeamMember) => void;
  onBack: () => void;
}

export function TeamPersonTasksScreen({
  api,
  getToken,
  person,
  verticalId,
  verticalName,
  onOpenMember,
  onBack,
}: TeamPersonTasksScreenProps) {
  const [tasks, setTasks] = useState<PersonTaskItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [teamError, setTeamError] = useState<unknown>(null);
  const [teamLoading, setTeamLoading] = useState(false);
  const hasTeam = ['head', 'ah'].includes(person.role.trim().toLowerCase());

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const response = await api.tasks(token, person.person_id);
      setTasks(response.tasks);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, person.person_id]);

  const loadTeam = useCallback(async () => {
    if (!hasTeam) return;
    setTeamLoading(true);
    setTeamError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      const response = verticalId
        ? await api.members(token, person.person_id, verticalId)
        : await api.members(token, person.person_id);
      setMembers(response.members);
    } catch (caught) {
      setTeamError(caught);
    } finally {
      setTeamLoading(false);
    }
  }, [api, getToken, hasTeam, person.person_id, verticalId]);

  useEffect(() => {
    load().catch(() => undefined);
    loadTeam().catch(() => undefined);
  }, [load, loadTeam]);

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Pressable accessibilityRole="button" onPress={onBack}>
        <Text style={styles.back}>‹ Back to team</Text>
      </Pressable>
      <View style={styles.personRow}>
        <View style={styles.identity}>
          <Text style={styles.heading}>{person.name}</Text>
          <Text style={styles.meta}>{[person.role, verticalName].filter(Boolean).join(' · ')}</Text>
        </View>
        <PersonCall name={person.name} phone={person.phone} />
      </View>
      <Text accessibilityRole="header" style={styles.section}>Assigned tasks</Text>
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
        <View testID="person-tasks-list">
          {tasks.map((item) => (
            <View key={item.id} testID={`person-task-row-${item.id}`} style={styles.row}>
              <Text style={styles.title}>{item.description}</Text>
              <Text style={styles.meta}>Status: {item.status}</Text>
              <Text style={styles.meta}>Vertical: {item.vertical?.name ?? 'Festival-wide'}</Text>
              <Text style={styles.meta}>Task: {item.task_state}</Text>
              <Text style={styles.meta}>Assignment: {item.assignment_status}</Text>
            </View>
          ))}
        </View>
      )}
      {hasTeam ? (
        <View>
          <Text accessibilityRole="header" style={styles.section}>Team members</Text>
          {teamLoading ? <ScreenState status="loading" /> : teamError ? (
            <ScreenState status="error" error={teamError} onRetry={loadTeam} />
          ) : members.length === 0 ? (
            <Text style={styles.meta}>No active reports.</Text>
          ) : members.map((member) => (
            <View key={member.person_id} style={[styles.row, styles.personRow]}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Open ${member.name}`}
                style={styles.identity}
                onPress={() => onOpenMember(member)}
              >
                <Text style={styles.title}>{member.name}</Text>
                <Text style={styles.meta}>{member.role}</Text>
              </Pressable>
              <PersonCall name={member.name} phone={member.phone} />
            </View>
          ))}
        </View>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flexGrow: 1,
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
    color: '#111827',
  },
  section: { fontSize: 16, fontWeight: '700', color: '#111827', marginTop: 20 },
  personRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  identity: { flex: 1 },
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
