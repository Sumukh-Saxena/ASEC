import React, { useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Person } from '../api/contract';
import { PushController } from '../push/pushController';
import { usePushState } from '../push/usePushState';
import { getRoleHomeConfig, HomeActionKey } from '../roles/roleConfig';
import { PUSH_EXPLANATION_MESSAGE, pushStatusLabel } from './messages';

export interface HomeScreenProps {
  me: Person;
  onSignOut: () => Promise<void> | void;
  /** Optional: the signed-in screen shows one quiet push line only. */
  push?: PushController;
  unreadCount?: number;
  approvalCount?: number;
  onOpenMyTasks?: () => void;
  onOpenOpenTasks?: () => void;
  onOpenCreatedTasks?: () => void;
  onOpenCreateTask?: () => void;
  onOpenVerticalOverview?: () => void;
  onOpenTeam?: () => void;
  onOpenApprovals?: () => void;
  onOpenSettings?: () => void;
  onOpenNotifications?: () => void;
  onOpenFestivalOverview?: () => void;
  onOpenFestivalHeads?: () => void;
  onOpenAhContacts?: () => void;
  onOpenAnnouncements?: () => void;
  onOpenFestivalTasks?: () => void;
  onOpenAssignedFestivalTasks?: () => void;
  onOpenCoordination?: () => void;
  onOpenEscalations?: () => void;
  onOpenAdminDashboard?: () => void;
}

/**
 * Signed-in home. Role and verticals come from the GET /me response passed in
 * by the session controller; no token is rendered or kept here.
 */
export function HomeScreen({
  me,
  onSignOut,
  push,
  unreadCount = 0,
  approvalCount = 0,
  onOpenMyTasks,
  onOpenOpenTasks,
  onOpenCreatedTasks,
  onOpenCreateTask,
  onOpenVerticalOverview,
  onOpenTeam,
  onOpenApprovals,
  onOpenSettings,
  onOpenNotifications,
  onOpenFestivalOverview,
  onOpenFestivalHeads,
  onOpenAhContacts,
  onOpenAnnouncements,
  onOpenFestivalTasks,
  onOpenAssignedFestivalTasks,
  onOpenCoordination,
  onOpenEscalations,
  onOpenAdminDashboard,
}: HomeScreenProps) {
  const pushState = usePushState(push);
  const [busy, setBusy] = useState(false);
  const roleConfig = getRoleHomeConfig(me.role);
  const verticals =
    me.vertical_ids.length === 0 ? 'None' : me.vertical_ids.join(', ');

  const signOut = async () => {
    setBusy(true);
    try {
      await onSignOut();
    } finally {
      setBusy(false);
    }
  };

  const actionLabel = (action: HomeActionKey): string => {
    switch (action) {
      case 'myTasks':
        return 'My tasks';
      case 'openTasks':
        return 'Open tasks';
      case 'createdTasks':
        return 'Created tasks';
      case 'createTask':
        return 'Create task';
      case 'verticalOverview':
        return 'Vertical overview';
      case 'team':
        return 'My team';
      case 'approvals':
        return approvalCount > 0
          ? `Approvals (${approvalCount})`
          : 'Approvals';
      case 'settings':
        return 'Settings';
      case 'notifications':
        return unreadCount > 0
          ? `Notifications (${unreadCount})`
          : 'Notifications';
      case 'festivalOverview': return 'Festival overview';
      case 'festivalHeads': return 'Heads directory';
      case 'ahContacts': return 'AH contacts';
      case 'announcements': return 'Announcements';
      case 'festivalTasks': return 'Festival tasks';
      case 'assignedFestivalTasks': return 'Tasks from FC';
      case 'coordination': return 'Coordination';
      case 'escalations': return 'Escalations';
      case 'adminDashboard': return 'Admin dashboard';
    }
  };

  const actionHandler = (action: HomeActionKey): (() => void) | undefined => {
    switch (action) {
      case 'myTasks':
        return onOpenMyTasks;
      case 'openTasks':
        return onOpenOpenTasks;
      case 'createdTasks':
        return onOpenCreatedTasks;
      case 'createTask':
        return onOpenCreateTask;
      case 'verticalOverview':
        return onOpenVerticalOverview;
      case 'team':
        return onOpenTeam;
      case 'approvals':
        return onOpenApprovals;
      case 'settings':
        return onOpenSettings;
      case 'notifications':
        return onOpenNotifications;
      case 'festivalOverview': return onOpenFestivalOverview;
      case 'festivalHeads': return onOpenFestivalHeads;
      case 'ahContacts': return onOpenAhContacts;
      case 'announcements': return onOpenAnnouncements;
      case 'festivalTasks': return onOpenFestivalTasks;
      case 'assignedFestivalTasks': return onOpenAssignedFestivalTasks;
      case 'coordination': return onOpenCoordination;
      case 'escalations': return onOpenEscalations;
      case 'adminDashboard': return onOpenAdminDashboard;
    }
  };

  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'bottom', 'left', 'right']}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <ScrollView
          testID="home-scroll"
          style={styles.flex}
          contentContainerStyle={styles.screen}
          keyboardShouldPersistTaps="handled"
        >
          <Text style={styles.title}>Signed in</Text>
          <Text style={styles.name}>{me.name}</Text>

          <Text style={styles.label}>Role</Text>
          <Text style={styles.value}>{me.role}</Text>

          <Text style={styles.label}>Verticals</Text>
          <Text style={styles.value}>{verticals}</Text>

          {roleConfig.unsupportedNote ? (
            <Text style={styles.note}>{roleConfig.unsupportedNote}</Text>
          ) : null}

          <View style={styles.actions}>
            {roleConfig.actions.map((action) => (
              <Pressable
                key={action}
                accessibilityRole="button"
                onPress={actionHandler(action)}
                style={styles.actionButton}
              >
                <Text style={styles.actionText}>{actionLabel(action)}</Text>
              </Pressable>
            ))}
          </View>

          {pushState ? (
            <>
              <Text style={styles.pushLine}>{pushStatusLabel(pushState)}</Text>
              {pushState === 'asking' ? (
                <Text style={styles.pushHint}>{PUSH_EXPLANATION_MESSAGE}</Text>
              ) : null}
            </>
          ) : null}

          <Pressable
            accessibilityRole="button"
            accessibilityState={{ disabled: busy }}
            disabled={busy}
            onPress={signOut}
            style={[styles.button, busy ? styles.buttonDisabled : null]}
          >
            {busy ? (
              <ActivityIndicator color="#ffffff" />
            ) : (
              <Text style={styles.buttonText}>Sign out</Text>
            )}
          </Pressable>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#ffffff',
  },
  flex: {
    flex: 1,
  },
  screen: {
    flexGrow: 1,
    justifyContent: 'center',
    padding: 24,
    paddingBottom: 40,
    backgroundColor: '#ffffff',
  },
  title: {
    fontSize: 26,
    fontWeight: '700',
    color: '#111827',
    marginBottom: 8,
  },
  name: {
    fontSize: 18,
    color: '#374151',
    marginBottom: 24,
  },
  label: {
    fontSize: 13,
    fontWeight: '600',
    color: '#6b7280',
    textTransform: 'uppercase',
    marginTop: 12,
  },
  value: {
    fontSize: 20,
    color: '#111827',
    marginTop: 2,
  },
  note: {
    marginTop: 16,
    fontSize: 14,
    color: '#4b5563',
  },
  actions: {
    marginTop: 20,
    gap: 10,
  },
  actionButton: {
    backgroundColor: '#1f2937',
    borderRadius: 8,
    paddingVertical: 12,
    paddingHorizontal: 16,
    alignItems: 'center',
  },
  actionText: {
    color: '#ffffff',
    fontSize: 16,
    fontWeight: '600',
  },
  button: {
    backgroundColor: '#b91c1c',
    borderRadius: 8,
    paddingVertical: 12,
    alignItems: 'center',
    marginTop: 24,
  },
  buttonDisabled: {
    backgroundColor: '#fca5a5',
  },
  buttonText: {
    color: '#ffffff',
    fontSize: 16,
    fontWeight: '600',
  },
  pushLine: {
    marginTop: 16,
    fontSize: 13,
    color: '#4b5563',
  },
  pushHint: {
    marginTop: 4,
    fontSize: 12,
    color: '#6b7280',
  },
});
