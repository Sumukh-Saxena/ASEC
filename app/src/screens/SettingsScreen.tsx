import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import appPackage from '../../package.json';
import { Person } from '../api/contract';
import { ApiError } from '../api/errors';
import { DashboardApi } from '../dashboard/dashboardApi';
import { PushController } from '../push/pushController';
import { usePushState } from '../push/usePushState';
import { messageForApiError, pushStatusLabel } from './messages';

export interface SettingsScreenProps {
  me: Person;
  api: DashboardApi;
  getToken: () => Promise<string | null>;
  push?: PushController;
  onSignOut: () => Promise<void> | void;
}

export function SettingsScreen({
  me,
  api,
  getToken,
  push,
  onSignOut,
}: SettingsScreenProps) {
  const [manager, setManager] = useState<Person | null>(null);
  const [managerLoaded, setManagerLoaded] = useState(false);
  const [managerLoading, setManagerLoading] = useState(true);
  const [managerError, setManagerError] = useState<string | null>(null);
  const [systemSettingsError, setSystemSettingsError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const pushState = usePushState(push);

  const loadManager = useCallback(async () => {
    setManagerLoading(true);
    setManagerError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const response = await api.manager(token);
      setManager(response.manager);
      setManagerLoaded(true);
    } catch (error) {
      setManagerError(messageForApiError(error));
    } finally {
      setManagerLoading(false);
    }
  }, [api, getToken]);

  useEffect(() => {
    loadManager().catch(() => undefined);
  }, [loadManager]);

  const openSystemSettings = async () => {
    setSystemSettingsError(null);
    try {
      await Linking.openSettings();
    } catch {
      setSystemSettingsError('Could not open system settings.');
    }
  };

  const signOut = async () => {
    setSigningOut(true);
    try {
      await onSignOut();
    } finally {
      setSigningOut(false);
    }
  };

  const verticals = me.vertical_ids.length === 0 ? 'None' : me.vertical_ids.join(', ');

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Settings</Text>

      <Text style={styles.label}>Name</Text>
      <Text style={styles.value}>{me.name}</Text>
      <Text style={styles.label}>Role</Text>
      <Text style={styles.value}>{me.role}</Text>
      <Text style={styles.label}>Verticals</Text>
      <Text style={styles.value}>{verticals}</Text>

      <Text style={styles.label}>Manager</Text>
      {managerLoading ? (
        <Text style={styles.meta}>Loading manager...</Text>
      ) : managerError ? (
        <View>
          <Text style={styles.error} accessibilityRole="alert">
            Could not load manager. {managerError}
          </Text>
          <Pressable
            accessibilityRole="button"
            testID="settings-manager-retry"
            onPress={() => loadManager().catch(() => undefined)}
            style={styles.secondaryButton}
          >
            <Text style={styles.secondaryButtonText}>Retry manager</Text>
          </Pressable>
        </View>
      ) : managerLoaded && manager ? (
        <Text style={styles.value}>{manager.name}</Text>
      ) : (
        <Text style={styles.value}>No manager listed</Text>
      )}

      <Text testID="settings-push-status" style={styles.meta}>
        {pushStatusLabel(pushState ?? 'unavailable')}
      </Text>
      <Pressable
        accessibilityRole="button"
        testID="settings-system-settings"
        onPress={() => openSystemSettings().catch(() => undefined)}
        style={styles.secondaryButton}
      >
        <Text style={styles.secondaryButtonText}>Open system settings</Text>
      </Pressable>
      {systemSettingsError ? (
        <Text accessibilityRole="alert" style={styles.error}>
          {systemSettingsError}
        </Text>
      ) : null}

      <Text style={styles.meta}>Version {appPackage.version}</Text>

      <Pressable
        accessibilityRole="button"
        accessibilityState={{ disabled: signingOut }}
        disabled={signingOut}
        onPress={() => signOut().catch(() => undefined)}
        style={[styles.signOutButton, signingOut ? styles.disabled : null]}
      >
        {signingOut ? (
          <ActivityIndicator color="#ffffff" />
        ) : (
          <Text style={styles.signOutText}>Sign out</Text>
        )}
      </Pressable>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 6, backgroundColor: '#ffffff', flexGrow: 1 },
  heading: { color: '#111827', fontSize: 24, fontWeight: '700', marginBottom: 10 },
  label: { color: '#6b7280', fontSize: 13, fontWeight: '600', marginTop: 12 },
  value: { color: '#111827', fontSize: 17 },
  meta: { color: '#4b5563', fontSize: 14, marginTop: 18 },
  error: { color: '#b91c1c', fontSize: 14, marginTop: 6 },
  secondaryButton: {
    alignSelf: 'flex-start',
    backgroundColor: '#e5e7eb',
    borderRadius: 8,
    paddingVertical: 10,
    paddingHorizontal: 14,
    marginTop: 8,
  },
  secondaryButtonText: { color: '#111827', fontWeight: '600' },
  signOutButton: {
    backgroundColor: '#b91c1c',
    borderRadius: 8,
    padding: 12,
    alignItems: 'center',
    marginTop: 28,
  },
  signOutText: { color: '#ffffff', fontWeight: '600' },
  disabled: { opacity: 0.6 },
});
