import React, { useCallback, useEffect, useState } from 'react';
import { FlatList, Pressable, StyleSheet, Text, View } from 'react-native';
import { TeamMember } from '../api/contract';
import { ApiError } from '../api/errors';
import { TeamApi } from '../teamApi';
import { ScreenState } from './ScreenState';
import { TeamPersonTasksScreen } from './TeamPersonTasksScreen';

export function TeamScreen({ api, getToken, role }: { api: TeamApi; getToken: () => Promise<string | null>; role: string }) {
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [selectedAh, setSelectedAh] = useState<TeamMember | null>(null);
  const [selectedPerson, setSelectedPerson] = useState<TeamMember | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(async (ah?: TeamMember) => {
    setLoading(true); setError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      const response = ah ? await api.members(token, ah.person_id) : await api.overview(token);
      setMembers(response.members); setSelectedAh(ah ?? null);
    } catch (caught) { setError(caught); }
    finally { setLoading(false); }
  }, [api, getToken]);
  useEffect(() => { load().catch(() => undefined); }, [load]);
  if (selectedPerson) {
    return <TeamPersonTasksScreen
      api={api}
      getToken={getToken}
      personId={selectedPerson.person_id}
      personName={selectedPerson.name}
      onBack={() => setSelectedPerson(null)}
    />;
  }
  if (loading) return <ScreenState status="loading" />;
  if (error) return <ScreenState status="error" error={error} onRetry={() => load(selectedAh ?? undefined).catch(() => undefined)} />;
  const isHead = role.trim().toLowerCase() === 'head';
  return <View style={styles.container}>
    {selectedAh ? <Pressable accessibilityRole="button" onPress={() => load().catch(() => undefined)}><Text style={styles.back}>‹ All AHs</Text></Pressable> : null}
    <Text style={styles.heading}>{selectedAh ? `${selectedAh.name}'s volunteers` : isHead ? 'AHs in your vertical' : 'Your volunteers'}</Text>
    {members.length === 0 ? <ScreenState status="empty" emptyMessage={selectedAh ? 'No active volunteers report to this AH.' : 'No active team members.'} /> :
      <FlatList data={members} keyExtractor={(item) => String(item.person_id)} renderItem={({ item }) => (
        <Pressable
          accessibilityRole="button"
          onPress={() => {
            const canDrill = isHead && !selectedAh && item.role.trim().toLowerCase() === 'ah';
            if (canDrill) {
              load(item).catch(() => undefined);
            } else {
              setSelectedPerson(item);
            }
          }}
          style={styles.row}
        >
          <Text style={styles.name}>{item.name}</Text><Text style={styles.role}>{item.role}</Text>
        </Pressable>
      )} />}
  </View>;
}
const styles = StyleSheet.create({ container: { flex: 1, backgroundColor: '#fff', padding: 16 }, heading: { fontSize: 20, fontWeight: '700', marginBottom: 12, color: '#111827' }, back: { color: '#1d4ed8', marginBottom: 12, fontSize: 16 }, row: { paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: '#e5e7eb' }, name: { fontSize: 16, color: '#111827' }, role: { color: '#6b7280', marginTop: 3 } });
