import React, { useCallback, useEffect, useState } from 'react';
import {
  FlatList,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { TeamMember, VerticalSummary } from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { PersonCall } from '../components/PersonCall';
import { LeaveRequestItem, TeamApi } from '../teamApi';
import { messageForApiError } from './messages';
import { ScreenState } from './ScreenState';
import { TeamPersonTasksScreen } from './TeamPersonTasksScreen';

export function TeamScreen({
  api,
  getToken,
  role,
  verticalIds = [],
  verticals = [],
}: {
  api: TeamApi;
  getToken: () => Promise<string | null>;
  role: string;
  verticalIds?: number[];
  verticals?: VerticalSummary[];
}) {
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [leaveRequests, setLeaveRequests] = useState<LeaveRequestItem[]>([]);
  const [path, setPath] = useState<TeamMember[]>([]);
  const selectedPerson = path[path.length - 1];
  const [confirmRemoveId, setConfirmRemoveId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const verticalNameById = new Map<number, string>(
    verticals.map((v) => [v.id, v.name]),
  );
  const verticalLabel = (vid: number) =>
    verticalNameById.get(vid) ?? `Vertical ${vid}`;

  const [newName, setNewName] = useState('');
  const [newRoll, setNewRoll] = useState('');
  const [selectedVerticalId, setSelectedVerticalId] = useState<number>(
    verticalIds[0] ?? 0,
  );
  const [actionBusy, setActionBusy] = useState(false);
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  const isHead = role.trim().toLowerCase() === 'head';
  const isAh = role.trim().toLowerCase() === 'ah';
  const isOrg = ['fc', 'fco'].includes(role.trim().toLowerCase());
  const directoryVertical = selectedVerticalId || (isOrg ? verticals[0]?.id : undefined);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      const response = directoryVertical
        ? await api.overview(token, directoryVertical)
        : await api.overview(token);
      setMembers(response.members);
      if (isAh && api.listLeaveRequests) {
        const lr = await api.listLeaveRequests(token);
        setLeaveRequests(lr.leave_requests);
      }
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [api, getToken, isAh, directoryVertical]);

  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  const handleAddVolunteer = async () => {
    if (!api.addVolunteer) return;
    const name = newName.trim();
    const roll = newRoll.trim();
    if (!name || !roll) {
      setActionMessage('Enter both name and roll number.');
      return;
    }
    if (/\s/.test(roll) || roll.includes('@')) {
      setActionMessage('Roll number cannot contain spaces or @.');
      return;
    }
    const vid = selectedVerticalId || verticalIds[0] || 0;
    if (!vid) {
      setActionMessage('No vertical available.');
      return;
    }
    setActionBusy(true);
    setActionMessage(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      const res = await api.addVolunteer(token, {
        vertical_id: vid,
        name,
        roll_number: roll,
      });
      setNewName('');
      setNewRoll('');
      setActionMessage(
        res.attached_existing
          ? `Attached existing volunteer: ${res.name}`
          : `Added volunteer: ${res.name}`,
      );
      await load();
    } catch (caught) {
      setActionMessage(messageForApiError(caught));
    } finally {
      setActionBusy(false);
    }
  };

  const handleRemoveVolunteer = async (personId: number) => {
    if (!api.removeVolunteer) return;
    const vid = selectedVerticalId || verticalIds[0] || 0;
    if (!vid) return;
    setActionBusy(true);
    setActionMessage(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      await api.removeVolunteer(token, personId, vid);
      setConfirmRemoveId(null);
      setActionMessage('Volunteer removed from vertical.');
      await load();
    } catch (caught) {
      setActionMessage(messageForApiError(caught));
    } finally {
      setActionBusy(false);
    }
  };

  const handleDecideLeave = async (
    requestId: number,
    decision: 'APPROVED' | 'DECLINED',
  ) => {
    if (!api.decideLeaveRequest) return;
    setActionBusy(true);
    setActionMessage(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      await api.decideLeaveRequest(token, requestId, decision);
      setActionMessage(`Leave request ${decision.toLowerCase()}.`);
      await load();
    } catch (caught) {
      setActionMessage(messageForApiError(caught));
    } finally {
      setActionBusy(false);
    }
  };

  if (selectedPerson) {
    return (
      <TeamPersonTasksScreen
        key={selectedPerson.person_id}
        api={api}
        getToken={getToken}
        person={selectedPerson}
        verticalId={directoryVertical}
        verticalName={directoryVertical ? verticalLabel(directoryVertical) : undefined}
        onOpenMember={(member) => setPath((previous) => [...previous, member])}
        onBack={() => setPath((previous) => previous.slice(0, -1))}
      />
    );
  }
  if (loading) return <ScreenState status="loading" />;
  if (error) {
    return (
      <ScreenState
        status="error"
        error={error}
        onRetry={() => load().catch(() => undefined)}
      />
    );
  }

  return (
    <View style={styles.container}>
      <Text style={styles.heading}>
        {isOrg ? 'Organization directory' : isHead ? 'AHs in your vertical' : 'Your volunteers'}
      </Text>
      {isOrg || verticalIds.length > 1 ? (
        <View style={styles.rowWrap}>
          {verticals.filter((vertical) => isOrg || verticalIds.includes(vertical.id)).map((vertical) => (
            <Button
              key={vertical.id}
              label={vertical.name}
              variant={directoryVertical === vertical.id ? 'primary' : 'secondary'}
              onPress={() => setSelectedVerticalId(vertical.id)}
            />
          ))}
        </View>
      ) : null}

      {isAh && api.addVolunteer ? (
        <View style={styles.addCard}>
          <Text style={styles.cardTitle}>Add volunteer</Text>
          <TextInput
            accessibilityLabel="Volunteer name"
            placeholder="Name"
            style={styles.input}
            value={newName}
            onChangeText={setNewName}
          />
          <TextInput
            accessibilityLabel="Volunteer roll number"
            autoCapitalize="none"
            placeholder="Roll number"
            style={styles.input}
            value={newRoll}
            onChangeText={setNewRoll}
          />
          <Button
            label="Add volunteer"
            loading={actionBusy}
            onPress={() => handleAddVolunteer().catch(() => undefined)}
          />
          {actionMessage ? (
            <Text style={styles.actionMsg}>{actionMessage}</Text>
          ) : null}
        </View>
      ) : null}

      {isAh && leaveRequests.length > 0 ? (
        <View style={styles.addCard}>
          <Text style={styles.cardTitle}>Pending leave requests</Text>
          {leaveRequests.map((req) => (
            <View key={req.id} style={styles.leaveRow}>
              <Text style={styles.name}>
                {req.person_name} — {req.vertical_name}
              </Text>
              {req.reason ? <Text style={styles.meta}>{req.reason}</Text> : null}
              <View style={styles.rowWrap}>
                <Button
                  label="Approve"
                  loading={actionBusy}
                  testID={`leave-approve-${req.id}`}
                  onPress={() =>
                    handleDecideLeave(req.id, 'APPROVED').catch(() => undefined)
                  }
                />
                <Button
                  variant="secondary"
                  label="Decline"
                  loading={actionBusy}
                  testID={`leave-decline-${req.id}`}
                  onPress={() =>
                    handleDecideLeave(req.id, 'DECLINED').catch(() => undefined)
                  }
                />
              </View>
            </View>
          ))}
        </View>
      ) : null}

      {members.length === 0 ? (
        <ScreenState
          status="empty"
          emptyMessage="No active team members."
        />
      ) : (
        <FlatList
          data={members}
          keyExtractor={(item) => String(item.person_id)}
          renderItem={({ item }) => (
              <View style={styles.row}>
                <View style={styles.memberRow}>
                  <Pressable accessibilityRole="button" onPress={() => setPath([item])}>
                    <Text style={styles.name}>{item.name}</Text>
                    <Text style={styles.role}>{item.role}</Text>
                    {item.google_display_name ? (
                      <Text style={styles.meta}>Google: {item.google_display_name}</Text>
                    ) : null}
                  </Pressable>
                  <PersonCall name={item.name} phone={item.phone} testID={`call-member-${item.person_id}`} />
                </View>
                <View style={styles.rowWrap}>
                  {isAh && api.removeVolunteer ? (
                    confirmRemoveId === item.person_id ? (
                      <View style={styles.rowWrap}>
                        <Button
                          variant="destructive"
                          label="Confirm remove"
                          loading={actionBusy}
                          testID={`confirm-remove-volunteer-${item.person_id}`}
                          onPress={() =>
                            handleRemoveVolunteer(item.person_id).catch(
                              () => undefined,
                            )
                          }
                        />
                        <Button
                          variant="secondary"
                          label="Cancel"
                          testID={`cancel-remove-volunteer-${item.person_id}`}
                          onPress={() => setConfirmRemoveId(null)}
                        />
                      </View>
                    ) : (
                      <Button
                        variant="destructive"
                        label="Remove"
                        testID={`remove-volunteer-${item.person_id}`}
                        onPress={() => setConfirmRemoveId(item.person_id)}
                      />
                    )
                  ) : null}
                </View>
              </View>
          )}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#fff', padding: 16 },
  heading: { fontSize: 20, fontWeight: '700', marginBottom: 12, color: '#111827' },
  addCard: {
    borderWidth: 1,
    borderColor: '#e5e7eb',
    borderRadius: 8,
    padding: 12,
    marginBottom: 12,
    gap: 8,
  },
  cardTitle: { fontSize: 15, fontWeight: '700', color: '#111827' },
  input: {
    borderWidth: 1,
    borderColor: '#9ca3af',
    borderRadius: 6,
    paddingHorizontal: 10,
    paddingVertical: 8,
    fontSize: 14,
    color: '#111827',
  },
  actionMsg: { fontSize: 13, color: '#1d4ed8' },
  leaveRow: { paddingVertical: 8, borderTopWidth: 1, borderTopColor: '#f3f4f6', gap: 6 },
  row: { paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: '#e5e7eb' },
  memberRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  rowWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 8 },
  name: { fontSize: 16, color: '#111827' },
  role: { color: '#6b7280', marginTop: 3 },
  meta: { color: '#4b5563', fontSize: 13, marginTop: 2 },
});
