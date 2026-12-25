import React, { useEffect, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { VerticalMember, VerticalSummary } from '../api/contract';
import { newIdempotencyKey } from '../api/client';
import { Button } from '../components/Button';
import { TasksApi } from '../tasks/tasksApi';
import {
  EMPTY_TASK_DESCRIPTION_MESSAGE,
  INVALID_PEOPLE_MESSAGE,
  messageForApiError,
} from './messages';

export interface CreateFcoTaskScreenProps {
  tasksApi: TasksApi;
  getToken: () => Promise<string | null>;
  verticals: VerticalSummary[];
  onCreated: (taskId: number) => void;
}

/**
 * FCO vertical task creation screen (FR-TSK-17, FR-UI-09).
 * Supports INTERNAL tasks (EXPLICIT via searchable AH/volunteer picker or OPEN).
 */
export function CreateFcoTaskScreen({
  tasksApi,
  getToken,
  verticals,
  onCreated,
}: CreateFcoTaskScreenProps) {
  const [selectedVerticalId, setSelectedVerticalId] = useState<number>(
    verticals[0]?.id ?? 0,
  );
  const [mode, setMode] = useState<'OPEN' | 'EXPLICIT'>('OPEN');
  const [description, setDescription] = useState('');
  const [peopleNeeded, setPeopleNeeded] = useState('');
  const [members, setMembers] = useState<VerticalMember[]>([]);
  const [membersLoading, setMembersLoading] = useState(false);
  const [membersError, setMembersError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setSelectedIds([]);
    setSearchQuery('');
    if (mode !== 'EXPLICIT' || !selectedVerticalId || !tasksApi.verticalMembers) {
      setMembers([]);
      setMembersError(null);
      setMembersLoading(false);
      return undefined;
    }
    let live = true;
    setMembersLoading(true);
    setMembersError(null);
    getToken()
      .then(async (token) => {
        if (!token) {
          throw new Error('Please sign in again.');
        }
        const response = await tasksApi.verticalMembers!(token, selectedVerticalId);
        if (live) {
          setMembers(response.members);
        }
      })
      .catch((caught) => {
        if (live) {
          setMembers([]);
          setMembersError(messageForApiError(caught));
        }
      })
      .finally(() => {
        if (live) {
          setMembersLoading(false);
        }
      });
    return () => {
      live = false;
    };
  }, [mode, selectedVerticalId, tasksApi, getToken]);

  const query = searchQuery.trim().toLowerCase();
  const filteredMembers = query
    ? members.filter(
        (m) =>
          m.name.toLowerCase().includes(query) ||
          m.roll_number.toLowerCase().includes(query),
      )
    : members;

  const toggleMember = (personId: number) => {
    setSelectedIds((prev) =>
      prev.includes(personId)
        ? prev.filter((id) => id !== personId)
        : [...prev, personId],
    );
  };

  const submit = async () => {
    const trimmed = description.trim();
    if (!trimmed) {
      setError(EMPTY_TASK_DESCRIPTION_MESSAGE);
      return;
    }
    if (!selectedVerticalId) {
      setError('Select a vertical.');
      return;
    }

    let assigneeIds: number[] = [];
    let count: number | null = null;
    let unlimited = false;
    if (mode === 'EXPLICIT') {
      if (selectedIds.length === 0) {
        setError('Select at least one assignee.');
        return;
      }
      assigneeIds = Array.from(new Set(selectedIds));
    } else if (peopleNeeded.trim() === '') {
      unlimited = true;
    } else {
      const parsed = Number(peopleNeeded.trim());
      if (!Number.isInteger(parsed) || parsed < 1) {
        setError(INVALID_PEOPLE_MESSAGE);
        return;
      }
      count = parsed;
    }

    setBusy(true);
    setError(null);
    try {
      const token = await getToken();
      if (!token) {
        setError('Please sign in again.');
        return;
      }
      const response = await tasksApi.create(
        token,
        {
          source_vertical_id: selectedVerticalId,
          responsible_vertical_id: selectedVerticalId,
          task_type: 'INTERNAL',
          assignment_mode: mode,
          description: trimmed,
          assignee_person_ids: mode === 'EXPLICIT' ? assigneeIds : [],
          people_needed: mode === 'OPEN' ? (count ?? undefined) : undefined,
          people_needed_unlimited: mode === 'OPEN' ? unlimited : false,
        },
        newIdempotencyKey(),
      );
      onCreated(response.task.id);
    } catch (caught) {
      setError(messageForApiError(caught));
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>Assign Vertical Task (FCO)</Text>
      <Text style={styles.note}>
        Heads of the selected vertical are notified and cannot edit, reassign,
        or cancel FCO-created tasks.
      </Text>

      <Text style={styles.label}>Vertical</Text>
      <View style={styles.rowWrap}>
        {verticals.map((v) => (
          <View key={v.id} style={styles.chip}>
            <Button
              label={v.name}
              variant={selectedVerticalId === v.id ? 'primary' : 'secondary'}
              onPress={() => setSelectedVerticalId(v.id)}
            />
          </View>
        ))}
      </View>

      <Text style={styles.label}>Assignment mode</Text>
      <View style={styles.rowWrap}>
        <View style={styles.chip}>
          <Button
            label="Open (volunteers)"
            variant={mode === 'OPEN' ? 'primary' : 'secondary'}
            onPress={() => setMode('OPEN')}
          />
        </View>
        <View style={styles.chip}>
          <Button
            label="Explicit (AH/volunteers)"
            variant={mode === 'EXPLICIT' ? 'primary' : 'secondary'}
            onPress={() => setMode('EXPLICIT')}
          />
        </View>
      </View>

      <Text style={styles.label}>Description</Text>
      <TextInput
        accessibilityLabel="Task description"
        multiline
        onChangeText={setDescription}
        placeholder="Describe the task"
        style={[styles.input, styles.multiline]}
        value={description}
      />

      {mode === 'OPEN' ? (
        <>
          <Text style={styles.label}>People needed (blank = unlimited)</Text>
          <TextInput
            accessibilityLabel="People needed"
            keyboardType="number-pad"
            onChangeText={setPeopleNeeded}
            placeholder="Unlimited"
            style={styles.input}
            value={peopleNeeded}
          />
        </>
      ) : (
        <>
          <Text style={styles.label}>
            Assignees ({selectedIds.length} selected)
          </Text>
          <TextInput
            accessibilityLabel="Search assignees"
            testID="fco-assignee-search"
            autoCapitalize="none"
            onChangeText={setSearchQuery}
            placeholder="Search by name or roll number"
            style={styles.input}
            value={searchQuery}
          />
          {membersLoading ? (
            <Text style={styles.note}>Loading members...</Text>
          ) : membersError ? (
            <Text accessibilityRole="alert" style={styles.error}>
              {membersError}
            </Text>
          ) : filteredMembers.length === 0 ? (
            <Text style={styles.note}>No matching AHs or volunteers.</Text>
          ) : (
            <View style={styles.pickerList}>
              {filteredMembers.map((member) => {
                const selected = selectedIds.includes(member.person_id);
                return (
                  <Pressable
                    key={member.person_id}
                    accessibilityRole="checkbox"
                    accessibilityState={{ checked: selected }}
                    testID={`fco-assignee-${member.person_id}`}
                    onPress={() => toggleMember(member.person_id)}
                    style={[
                      styles.pickerRow,
                      selected ? styles.pickerRowSelected : null,
                    ]}
                  >
                    <Text style={styles.pickerName}>
                      {selected ? '✓ ' : ''}
                      {member.name} ({member.role})
                    </Text>
                    <Text style={styles.pickerRoll}>{member.roll_number}</Text>
                  </Pressable>
                );
              })}
            </View>
          )}
        </>
      )}

      {error ? (
        <Text accessibilityRole="alert" style={styles.error}>
          {error}
        </Text>
      ) : null}

      <Button label="Create task" loading={busy} onPress={submit} />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 16, backgroundColor: '#ffffff' },
  title: { fontSize: 22, fontWeight: '700', color: '#111827', marginBottom: 8 },
  note: { fontSize: 13, color: '#4b5563', marginBottom: 16 },
  label: { fontSize: 14, fontWeight: '600', color: '#111827', marginTop: 12, marginBottom: 6 },
  rowWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: { marginRight: 8, marginBottom: 8 },
  input: {
    borderWidth: 1,
    borderColor: '#9ca3af',
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 15,
    color: '#111827',
    marginBottom: 12,
  },
  multiline: { minHeight: 88, textAlignVertical: 'top' },
  pickerList: {
    borderWidth: 1,
    borderColor: '#e5e7eb',
    borderRadius: 8,
    marginBottom: 12,
  },
  pickerRow: {
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: '#f3f4f6',
  },
  pickerRowSelected: {
    backgroundColor: '#eff6ff',
  },
  pickerName: { fontSize: 15, fontWeight: '600', color: '#111827' },
  pickerRoll: { fontSize: 13, color: '#4b5563', marginTop: 2 },
  error: { color: '#b91c1c', fontSize: 14, marginBottom: 12 },
});
