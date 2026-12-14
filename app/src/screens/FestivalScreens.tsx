import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { AhContact, FestivalAnnouncement, FestivalHeadDirectoryEntry, FestivalOverviewVertical, FestivalTaskAssignee, FestivalTask } from '../api/contract';
import { FestivalApi } from '../festival/festivalApi';

type GetToken = () => Promise<string | null>;
type Vertical = { id: number; name: string };

function key(): string { return `fcfco-${Date.now()}-${Math.random().toString(36).slice(2)}`; }
function Button({ label, onPress, testID }: { label: string; onPress: () => void; testID?: string }) {
  return <Pressable accessibilityRole="button" testID={testID} onPress={onPress} style={{ padding: 12 }}><Text>{label}</Text></Pressable>;
}
function Message({ value }: { value: string }) { return <Text>{value}</Text>; }

export function FestivalOverviewScreen({ api, getToken }: { api: FestivalApi; getToken: GetToken }) {
  const [verticals, setVerticals] = useState<FestivalOverviewVertical[]>([]);
  useEffect(() => { let live = true; void getToken().then(async (token) => { if (!token) return; const result = await api.overview(token); if (live) setVerticals(result.verticals); }); return () => { live = false; }; }, [api, getToken]);
  return <ScrollView><Text>Festival overview</Text>{verticals.map((v) => <View key={v.vertical_id}><Text>{v.name}</Text><Text>{v.task_progress.total} tasks · {v.task_progress.completed} completed</Text><Text>{v.heads.map((h) => h.name).join(', ')}</Text></View>)}</ScrollView>;
}

export function FestivalHeadsDirectoryScreen({ api, getToken }: { api: FestivalApi; getToken: GetToken }) {
  const [heads, setHeads] = useState<FestivalHeadDirectoryEntry[]>([]);
  useEffect(() => { let live = true; void getToken().then(async (token) => { if (!token) return; const result = await api.heads(token); if (live) setHeads(result.heads); }); return () => { live = false; }; }, [api, getToken]);
  return <ScrollView><Text>Heads directory</Text>{heads.map((head) => <View key={head.person_id}><Text>{head.name}</Text><Text>{head.phone}</Text><Text>{head.verticals.map((v) => v.name).join(', ')}</Text></View>)}</ScrollView>;
}

export function AhContactLookupScreen({ api, verticals, getToken }: { api: FestivalApi; verticals: Vertical[]; getToken: GetToken }) {
  const [selected, setSelected] = useState<number | null>(null);
  const [contacts, setContacts] = useState<AhContact[]>([]);
  const choose = async (id: number) => { setSelected(id); setContacts([]); const token = await getToken(); if (token) setContacts((await api.ahContacts(token, id)).ah_contacts); };
  return <ScrollView><Text>Select one vertical</Text>{verticals.map((v) => <Button key={v.id} label={v.name} onPress={() => void choose(v.id)} />)}{selected !== null ? contacts.map((contact) => <View key={contact.person_id}><Text>{contact.name}</Text><Text>{contact.phone}</Text></View>) : null}</ScrollView>;
}

export type FestivalAnnouncementMode = 'compose' | 'feed' | 'sent';
export function FestivalAnnouncementsScreen({ api, mode, verticals, getToken, canManage = false }: { api: FestivalApi; mode: FestivalAnnouncementMode; verticals: Vertical[]; getToken: GetToken; canManage?: boolean }) {
  const [activeMode, setActiveMode] = useState(mode);
  const [announcements, setAnnouncements] = useState<FestivalAnnouncement[]>([]);
  const [content, setContent] = useState('');
  const [selected, setSelected] = useState<number[]>([]);
  const [allVerticals, setAllVerticals] = useState(false);
  const [message, setMessage] = useState('');
  const load = useCallback(async () => { const token = await getToken(); if (!token) return; const result = activeMode === 'sent' ? await api.sentAnnouncements(token) : await api.announcementFeed(token); setAnnouncements(result.announcements); }, [api, getToken, activeMode]);
  useEffect(() => { if (activeMode !== 'compose') void load(); }, [load, activeMode]);
  const publish = async () => { const token = await getToken(); if (!token || !content.trim()) return; await api.publishAnnouncement(token, { content: content.trim(), vertical_ids: allVerticals ? null : selected, all_verticals: allVerticals }, key()); setMessage('Announcement sent'); setContent(''); };
  return <ScrollView>{canManage ? <View><Button label="Feed" onPress={() => setActiveMode('feed')} /><Button label="Compose" onPress={() => setActiveMode('compose')} /><Button label="Sent" onPress={() => setActiveMode('sent')} /></View> : null}{activeMode === 'compose' ? <><Text>Compose announcement</Text><TextInput testID="announcement-content" value={content} onChangeText={setContent} multiline placeholder="Announcement" />{verticals.map((v) => <Button key={v.id} label={`${selected.includes(v.id) ? '✓ ' : ''}${v.name}`} onPress={() => { setAllVerticals(false); setSelected((old) => old.includes(v.id) ? old.filter((id) => id !== v.id) : [...old, v.id]); }} />)}<Button label={allVerticals ? '✓ All verticals' : 'All verticals'} onPress={() => { setAllVerticals(true); setSelected([]); }} /><Button label="Publish" testID="announcement-publish" onPress={() => void publish()} /><Message value={message} /></> : <><Text>{activeMode === 'sent' ? 'Sent announcements' : 'Announcements'}</Text>{announcements.map((item) => <View key={item.id}><Text>{item.sender_name}</Text><Text>{item.content}</Text><Text>{new Date(item.published_at).toLocaleString()}</Text></View>)}</>}</ScrollView>;
}

export function FestivalTaskCreateScreen({ api, getToken, onCreated }: { api: FestivalApi; getToken: GetToken; onCreated: () => void }) {
  const [assignees, setAssignees] = useState<FestivalTaskAssignee[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [description, setDescription] = useState('');
  useEffect(() => { let live = true; void getToken().then(async (token) => { if (!token) return; const result = await api.taskAssignees(token); if (live) setAssignees(result.assignees); }); return () => { live = false; }; }, [api, getToken]);
  const create = async () => { const token = await getToken(); if (!token || selected === null || !description.trim()) return; await api.createTask(token, { assignee_person_id: selected, description: description.trim() }, key()); onCreated(); };
  return <ScrollView><Text>Assign festival task</Text>{assignees.map((entry) => <Button key={entry.person_id} label={`${selected === entry.person_id ? '✓ ' : ''}${entry.name} (${entry.role})`} onPress={() => setSelected(entry.person_id)} />)}<TextInput testID="festival-task-description" value={description} onChangeText={setDescription} placeholder="Task description" /><Button label="Assign task" testID="festival-task-create" onPress={() => void create()} /></ScrollView>;
}

export function FestivalTaskListScreen({ api, mode, getToken, onCreate }: { api: FestivalApi; mode: 'assignedByMe' | 'assignedToMe'; getToken: GetToken; onCreate?: () => void }) {
  const [tasks, setTasks] = useState<FestivalTask[]>([]);
  const load = useCallback(async () => { const token = await getToken(); if (!token) return; const result = mode === 'assignedByMe' ? await api.assignedTasksByMe(token) : await api.assignedTasksToMe(token); setTasks(result.festival_tasks); }, [api, getToken, mode]);
  useEffect(() => { void load(); }, [load]);
  const cancel = async (task: FestivalTask) => { const token = await getToken(); if (token) { await api.cancelTask(token, task.id, {}, key()); await load(); } };
  const advance = async (task: FestivalTask) => { const token = await getToken(); if (!token) return; await api.updateTaskStatus(token, task.id, { status: task.status === 'NOT_STARTED' ? 'IN_PROGRESS' : 'COMPLETED' }, key()); await load(); };
  return <ScrollView><Text>{mode === 'assignedByMe' ? 'Tasks I assigned' : 'Tasks from FC'}</Text>{onCreate ? <Button label="Assign task" onPress={onCreate} /> : null}{tasks.map((task) => <View key={task.id}><Text>{task.description}</Text><Text>{task.assignee.name} · {task.status}</Text>{mode === 'assignedByMe' && task.status !== 'COMPLETED' && task.status !== 'CANCELLED' ? <Button label="Cancel task" testID={`festival-task-cancel-${task.id}`} onPress={() => void cancel(task)} /> : null}{mode === 'assignedToMe' && task.status !== 'COMPLETED' && task.status !== 'CANCELLED' ? <Button label="Update status" testID={`festival-task-status-${task.id}`} onPress={() => void advance(task)} /> : null}</View>)}</ScrollView>;
}
