import React, { useCallback, useEffect, useState } from 'react';
import { Linking, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import appPackage from '../../package.json';
import { Person, VerticalManagerEntry } from '../api/contract';
import { ApiError } from '../api/errors';
import { Button } from '../components/Button';
import { DashboardApi } from '../dashboard/dashboardApi';
import { PushController } from '../push/pushController';
import { usePushState } from '../push/usePushState';
import { spacing } from '../theme/tokens';
import { messageForApiError, pushStatusLabel } from './messages';

export interface SettingsScreenProps {
  me: Person;
  api: DashboardApi;
  getToken: () => Promise<string | null>;
  push?: PushController;
  onSignOut: () => Promise<void> | void;
  onRequestLeave?: (verticalId: number) => Promise<void>;
  savePhone?: (phone: string) => Promise<void>;
}

export function SettingsScreen({
  me,
  api,
  getToken,
  push,
  onSignOut,
  onRequestLeave,
  savePhone,
}: SettingsScreenProps) {
  const [managers, setManagers] = useState<VerticalManagerEntry[]>([]);
  const [managerLoaded, setManagerLoaded] = useState(false);
  const [managerLoading, setManagerLoading] = useState(true);
  const [managerError, setManagerError] = useState<string | null>(null);
  const [leaveMessage, setLeaveMessage] = useState<string | null>(null);
  const [leaveBusy, setLeaveBusy] = useState(false);
  const [phoneInput, setPhoneInput] = useState(me.phone ?? '');
  const [phoneBusy, setPhoneBusy] = useState(false);
  const [phoneMessage, setPhoneMessage] = useState<string | null>(null);
  const [phoneError, setPhoneError] = useState<string | null>(null);
  const [systemSettingsError, setSystemSettingsError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const pushState = usePushState(push);

  const handleSavePhone = async () => {
    if (!savePhone) return;
    const trimmed = phoneInput.trim();
    if (!trimmed) {
      setPhoneError('Enter a valid phone number.');
      setPhoneMessage(null);
      return;
    }
    setPhoneBusy(true);
    setPhoneError(null);
    setPhoneMessage(null);
    try {
      await savePhone(trimmed);
      setPhoneMessage('Phone number updated.');
    } catch (caught) {
      setPhoneError(messageForApiError(caught));
    } finally {
      setPhoneBusy(false);
    }
  };

  const loadManager = useCallback(async () => {
    setManagerLoading(true);
    setManagerError(null);
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      const response = await api.manager(token);
      setManagers(response.managers);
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

      <Text style={styles.label}>Phone</Text>
      <Text style={styles.value}>{me.phone ? me.phone : 'Not set'}</Text>
      {savePhone ? (
        <View style={styles.phoneSection}>
          <TextInput
            accessibilityLabel="Phone number"
            testID="settings-phone-input"
            keyboardType="phone-pad"
            placeholder="e.g. +919876543210"
            style={styles.input}
            value={phoneInput}
            onChangeText={setPhoneInput}
          />
          <Button
            label="Save phone"
            variant="secondary"
            loading={phoneBusy}
            testID="settings-phone-save"
            onPress={() => handleSavePhone().catch(() => undefined)}
            style={styles.secondaryButton}
          />
          {phoneMessage ? (
            <Text style={styles.meta}>{phoneMessage}</Text>
          ) : null}
          {phoneError ? (
            <Text accessibilityRole="alert" style={styles.error}>
              {phoneError}
            </Text>
          ) : null}
        </View>
      ) : null}

      <Text style={styles.label}>Manager</Text>
      {managerLoading ? (
        <Text style={styles.meta}>Loading manager...</Text>
      ) : managerError ? (
        <View>
          <Text style={styles.error} accessibilityRole="alert">
            Could not load manager. {managerError}
          </Text>
          <Button
            label="Retry manager"
            variant="secondary"
            testID="settings-manager-retry"
            onPress={() => loadManager().catch(() => undefined)}
            style={styles.secondaryButton}
          />
        </View>
      ) : managerLoaded && managers.length > 0 ? (
        <View>
          {managers.map((entry) => (
            <View key={entry.vertical_id}>
              <Text style={styles.value}>
                {entry.vertical_name}: {entry.manager ? entry.manager.name : 'No manager listed'}
              </Text>
              {me.role.trim().toLowerCase() === 'volunteer' && onRequestLeave ? (
                <Button
                  label={`Request to leave ${entry.vertical_name}`}
                  variant="secondary"
                  loading={leaveBusy}
                  testID={`leave-request-${entry.vertical_id}`}
                  onPress={async () => {
                    setLeaveBusy(true);
                    setLeaveMessage(null);
                    try {
                      await onRequestLeave(entry.vertical_id);
                      setLeaveMessage(`Leave request sent for ${entry.vertical_name}.`);
                    } catch (err) {
                      setLeaveMessage(messageForApiError(err));
                    } finally {
                      setLeaveBusy(false);
                    }
                  }}
                  style={styles.secondaryButton}
                />
              ) : null}
            </View>
          ))}
          {leaveMessage ? <Text style={styles.meta}>{leaveMessage}</Text> : null}
        </View>
      ) : (
        <Text style={styles.value}>No manager listed</Text>
      )}

      <Text testID="settings-push-status" style={styles.meta}>
        {pushStatusLabel(pushState ?? 'unavailable')}
      </Text>
      <Button
        label="Open system settings"
        variant="secondary"
        testID="settings-system-settings"
        onPress={() => openSystemSettings().catch(() => undefined)}
        style={styles.secondaryButton}
      />
      {systemSettingsError ? (
        <Text accessibilityRole="alert" style={styles.error}>
          {systemSettingsError}
        </Text>
      ) : null}

      <Text style={styles.meta}>Version {appPackage.version}</Text>

      <Button
        label="Sign out"
        variant="destructive"
        loading={signingOut}
        onPress={() => signOut().catch(() => undefined)}
        style={styles.signOutButton}
      />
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
  phoneSection: { marginTop: 6 },
  input: {
    borderWidth: 1,
    borderColor: '#9ca3af',
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 15,
    color: '#111827',
  },
  secondaryButton: {
    alignSelf: 'flex-start',
    marginTop: spacing.md,
  },
  signOutButton: {
    marginTop: spacing['5xl'],
  },
});
