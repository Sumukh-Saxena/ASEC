import React, { useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { Person } from '../api/contract';
import { PushController } from '../push/pushController';
import { PUSH_EXPLANATION_MESSAGE, pushStatusLabel } from './messages';

export interface HomeScreenProps {
  me: Person;
  onSignOut: () => Promise<void> | void;
  /** Optional: the signed-in screen shows one quiet push line only. */
  push?: PushController;
}

/**
 * Signed-in home. Role and verticals come from the GET /me response passed in
 * by the session controller; no token is rendered or kept here.
 */
export function HomeScreen({ me, onSignOut, push }: HomeScreenProps) {
  const pushState = usePushState(push);
  const [busy, setBusy] = useState(false);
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

  return (
    <View style={styles.screen}>
      <Text style={styles.title}>Signed in</Text>
      <Text style={styles.name}>{me.name}</Text>

      <Text style={styles.label}>Role</Text>
      <Text style={styles.value}>{me.role}</Text>

      <Text style={styles.label}>Verticals</Text>
      <Text style={styles.value}>{verticals}</Text>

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
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {    flex: 1,
    justifyContent: 'center',
    padding: 24,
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
  button: {
    backgroundColor: '#b91c1c',
    borderRadius: 8,
    paddingVertical: 12,
    alignItems: 'center',
    marginTop: 32,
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
    fontSize: 14,
    color: '#374151',
    marginTop: 24,
  },
  pushHint: {
    fontSize: 13,
    color: '#6b7280',
    marginTop: 4,
  },
});

const NO_PUSH_SUBSCRIBE = () => () => undefined;
const NO_PUSH_STATE = () => null;

/** Subscribes to the push state machine when the screen was given one. */
function usePushState(push?: PushController) {
  return React.useSyncExternalStore(
    push ? push.subscribe : NO_PUSH_SUBSCRIBE,
    push ? push.getState : NO_PUSH_STATE,
    push ? push.getState : NO_PUSH_STATE,
  );
}
