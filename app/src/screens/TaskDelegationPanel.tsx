import React, { useCallback, useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';
import { newIdempotencyKey } from '../api/client';
import { DelegationCandidate, Person, TaskDelegation, TaskItem } from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { DelegationChange, DelegationsApi } from '../tasks/delegationsApi';
import { colors, spacing } from '../theme/tokens';
import { messageForApiError } from './messages';

type Picker = { parentId?: number; replaceId?: number };

export function TaskDelegationPanel({ task, me, api, getToken }: {
  task: TaskItem;
  me: Person;
  api: DelegationsApi;
  getToken: () => Promise<string | null>;
}) {
  const [items, setItems] = useState<TaskDelegation[]>([]);
  const [picker, setPicker] = useState<Picker | null>(null);
  const [candidates, setCandidates] = useState<DelegationCandidate[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [cancelId, setCancelId] = useState<number | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);
  const retry = useRef<{ payload: string; key: string } | null>(null);
  const canDelegate = ['fc', 'fco', 'head', 'ah'].includes(me.role.trim().toLowerCase());
  const live = task.cancellation === 'ACTIVE' && !['PENDING', 'DENIED'].includes(task.approval_state ?? '');

  const requireToken = useCallback(async () => {
    const token = await getToken();
    if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
    return token;
  }, [getToken]);

  const load = useCallback(async () => {
    if (task.approval_state === 'PENDING' || task.approval_state === 'DENIED') return;
    setItems(await api.list(await requireToken(), task.id));
  }, [api, requireToken, task.id, task.approval_state]);

  useEffect(() => {
    load().catch((caught) => setError(messageForApiError(caught)));
  }, [load]);

  async function run(payload: object, work: (token: string, key: string) => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    const serialized = JSON.stringify(payload);
    if (retry.current?.payload !== serialized) {
      retry.current = { payload: serialized, key: newIdempotencyKey() };
    }
    try {
      await work(await requireToken(), retry.current.key);
      retry.current = null;
      setPicker(null);
      setCancelId(null);
      await load();
    } catch (caught) {
      setError(messageForApiError(caught));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  const change = (id: number, body: DelegationChange) =>
    run({ id, ...body }, (token, key) => api.change(token, id, body, key));

  async function openPicker(next: Picker) {
    setBusy(true);
    setError(null);
    try {
      setCandidates(await api.candidates(await requireToken(), task.id, next.parentId));
      setSelected([]);
      setPicker(next);
    } catch (caught) {
      setError(messageForApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  const assignment = task.my_assignment;
  const canDelegateAssignment = live && canDelegate &&
    assignment?.agreement === 'ACCEPTED' && assignment.work_status !== 'COMPLETED';

  return (
    <View style={styles.panel}>
      {items.length > 0 ? <Text style={styles.heading}>Delegated work</Text> : null}
      {items.map((item) => {
        const mine = item.delegated_to_person_id === me.id;
        const sent = item.delegated_by_person_id === me.id;
        const active = live && !item.cancelled && item.work_status !== 'COMPLETED';
        const accepted = item.agreement === 'ACCEPTED';
        return (
          <View key={item.id} style={styles.row}>
            <Text style={styles.heading}>{item.delegated_by_name} → {item.delegated_to_name}</Text>
            <Text>{item.cancelled ? 'CANCELLED' : `${item.agreement} · ${item.work_status}`}</Text>
            {active && mine && item.agreement === 'AWAITING' ? (
              <View style={styles.buttons}>
                <Button label="Accept delegated work" disabled={busy} onPress={() => change(item.id, { type: 'agreement', agreement: 'ACCEPTED' })} />
                <Button label="Deny delegated work" variant="secondary" disabled={busy} onPress={() => change(item.id, { type: 'agreement', agreement: 'DENIED' })} />
              </View>
            ) : null}
            {active && mine && accepted ? (
              <View style={styles.buttons}>
                {canDelegate ? <Button label="Delegate this assignment" disabled={busy} onPress={() => openPicker({ parentId: item.id })} /> : null}
                <Button
                  label={item.work_status === 'NOT_STARTED' ? 'Start delegated work' : 'Complete delegated work'}
                  disabled={busy || (item.work_status === 'IN_PROGRESS' && item.active_child_count > 0)}
                  onPress={() => change(item.id, { type: 'status', status: item.work_status === 'NOT_STARTED' ? 'IN_PROGRESS' : 'COMPLETED' })}
                />
                {item.active_child_count > 0 ? <Text>Downstream work is still open.</Text> : null}
              </View>
            ) : null}
            {active && sent ? (
              <View style={styles.buttons}>
                <Button label="Reassign delegation" variant="secondary" disabled={busy} onPress={() => openPicker({ parentId: item.parent_delegation_id ?? undefined, replaceId: item.id })} />
                {item.agreement !== 'DENIED' ? <Button label="Cancel delegation" variant="secondary" disabled={busy} onPress={() => { setCancelId(item.id); setReason(''); }} /> : null}
                {cancelId === item.id ? (
                  <>
                    <TextInput style={styles.input} accessibilityLabel="Delegation cancellation reason" value={reason} onChangeText={setReason} />
                    <Button label="Confirm cancellation" variant="destructive" disabled={busy || !reason.trim()} onPress={() => change(item.id, { type: 'cancel', reason: reason.trim() })} />
                    <Button label="Keep delegation" variant="secondary" disabled={busy} onPress={() => setCancelId(null)} />
                  </>
                ) : null}
              </View>
            ) : null}
          </View>
        );
      })}
      {canDelegateAssignment ? <Button label="Delegate work" disabled={busy} onPress={() => openPicker({})} /> : null}
      {picker ? (
        <View style={styles.buttons}>
          <Text style={styles.heading}>{picker.replaceId ? 'Select a replacement' : 'Select recipients'}</Text>
          {candidates.length === 0 ? <Text>No eligible recipients.</Text> : null}
          {candidates.map((person) => (
            <Button
              key={person.person_id}
              label={`${person.name} · ${person.role}`}
              variant={selected.includes(person.person_id) ? 'primary' : 'secondary'}
              accessibilityState={{ selected: selected.includes(person.person_id) }}
              disabled={busy}
              onPress={() => setSelected((previous) => picker.replaceId ? [person.person_id] :
                previous.includes(person.person_id) ? previous.filter((id) => id !== person.person_id) : [...previous, person.person_id])}
            />
          ))}
          <Button
            label={picker.replaceId ? 'Confirm reassignment' : 'Confirm delegation'}
            disabled={busy || selected.length === 0}
            onPress={() => picker.replaceId
              ? change(picker.replaceId, { type: 'reassign', recipient_person_id: selected[0] })
              : run({ selected, parent: picker.parentId }, (token, key) => api.create(token, task.id, selected, key, picker.parentId))}
          />
          <Button label="Close recipient picker" variant="secondary" disabled={busy} onPress={() => setPicker(null)} />
        </View>
      ) : null}
      {error ? <Text accessibilityRole="alert">{error}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  panel: { gap: spacing.md },
  row: { borderTopWidth: 1, borderColor: colors.borderLight, gap: spacing.md, paddingVertical: spacing.xl },
  heading: { color: colors.textPrimary, fontWeight: '700' },
  buttons: { gap: spacing.md },
  input: { borderWidth: 1, borderColor: colors.border, padding: spacing.md },
});
