import React from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';
import { Button } from '../components/Button';
import {
  isRetryableApiError,
  LOADING_MESSAGE,
  messageForApiError,
} from './messages';

export interface ScreenStateProps {
  status: 'loading' | 'empty' | 'error';
  emptyMessage?: string;
  error?: unknown;
  onRetry?: () => void;
}

export function ScreenState({
  status,
  emptyMessage = 'Nothing here yet.',
  error,
  onRetry,
}: ScreenStateProps) {
  if (status === 'loading') {
    return (
      <View style={styles.center}>
        <ActivityIndicator size="large" color="#111827" />
        <Text style={styles.message}>{LOADING_MESSAGE}</Text>
      </View>
    );
  }

  if (status === 'empty') {
    return (
      <View style={styles.center}>
        <Text style={styles.message}>{emptyMessage}</Text>
      </View>
    );
  }

  const canRetry = Boolean(onRetry) && isRetryableApiError(error);
  return (
    <View style={styles.center}>
      <Text style={styles.errorText}>{messageForApiError(error)}</Text>
      {canRetry ? <Button label="Retry" onPress={onRetry} /> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  center: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 24,
  },
  message: {
    marginTop: 12,
    fontSize: 16,
    color: '#4b5563',
    textAlign: 'center',
  },
  errorText: {
    fontSize: 16,
    color: '#b91c1c',
    textAlign: 'center',
    marginBottom: 16,
  },
});
