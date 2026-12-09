import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { newIdempotencyKey } from '../api/client';
import { NotificationItem } from '../api/contract';
import { ApiError } from '../api/errors';
import { NotificationsApi } from '../notifications/notificationsApi';
import { messageForApiError, NO_NOTIFICATIONS_MESSAGE } from './messages';
import { ScreenState } from './ScreenState';

export interface NotificationInboxScreenProps {
  api: NotificationsApi;
  getToken: () => Promise<string | null>;
  onUnreadCountChange?: (count: number) => void;
  bannerMessage?: string | null;
}

export function NotificationInboxScreen({
  api,
  getToken,
  onUnreadCountChange,
  bannerMessage,
}: NotificationInboxScreenProps) {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const inFlightRef = useRef<Set<number>>(new Set());
  const keysRef = useRef<Map<number, string>>(new Map());

  const updateUnread = useCallback(
    (list: NotificationItem[]) => {
      onUnreadCountChange?.(list.filter((n) => n.read_at === null).length);
    },
    [onUnreadCountChange],
  );

  const load = useCallback(
    async (isRefresh = false) => {
      if (isRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setLoadError(null);
      try {
        const token = await getToken();
        if (!token) {
          throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
        }
        const res = await api.list(token);
        setItems(res.notifications);
        updateUnread(res.notifications);
      } catch (error) {
        setLoadError(error);
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [api, getToken, updateUnread],
  );

  useEffect(() => {
    load(false).catch(() => undefined);
  }, [load]);

  const handlePress = async (item: NotificationItem) => {
    if (item.read_at !== null) {
      return;
    }
    if (inFlightRef.current.has(item.notification_id)) {
      return;
    }
    inFlightRef.current.add(item.notification_id);
    setActionError(null);

    let key = keysRef.current.get(item.notification_id);
    if (!key) {
      key = newIdempotencyKey();
      keysRef.current.set(item.notification_id, key);
    }

    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      await api.markRead(token, item.notification_id, key);
      keysRef.current.delete(item.notification_id);
      setItems((prev) => {
        const next = prev.map((n) =>
          n.notification_id === item.notification_id
            ? { ...n, read_at: n.read_at ?? 'read' }
            : n,
        );
        updateUnread(next);
        return next;
      });
    } catch (error) {
      setActionError(messageForApiError(error));
    } finally {
      inFlightRef.current.delete(item.notification_id);
    }
  };

  if (loading && items.length === 0) {
    return <ScreenState status="loading" />;
  }

  if (loadError && items.length === 0) {
    return (
      <ScreenState
        status="error"
        error={loadError}
        onRetry={() => {
          load(false).catch(() => undefined);
        }}
      />
    );
  }

  if (items.length === 0) {
    return <ScreenState status="empty" emptyMessage={NO_NOTIFICATIONS_MESSAGE} />;
  }

  return (
    <View style={styles.container}>
      {bannerMessage ? <Text style={styles.banner}>{bannerMessage}</Text> : null}
      {actionError ? <Text style={styles.actionError}>{actionError}</Text> : null}
      <FlatList
        testID="notifications-list"
        data={items}
        keyExtractor={(item) => String(item.notification_id)}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => {
              load(true).catch(() => undefined);
            }}
          />
        }
        renderItem={({ item }) => {
          const unread = item.read_at === null;
          return (
            <Pressable
              testID={`notification-item-${item.notification_id}`}
              accessibilityRole="button"
              onPress={() => {
                handlePress(item).catch(() => undefined);
              }}
              style={[styles.row, unread ? styles.rowUnread : null]}
            >
              <View style={styles.rowHeader}>
                <Text style={styles.title}>{item.title}</Text>
                {unread ? <Text style={styles.badge}>Unread</Text> : null}
              </View>
              <Text style={styles.body}>{item.body}</Text>
              <Text style={styles.meta}>{item.created_at}</Text>
            </Pressable>
          );
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#ffffff',
  },
  banner: {
    backgroundColor: '#fef3c7',
    color: '#92400e',
    padding: 12,
    fontSize: 13,
  },
  actionError: {
    backgroundColor: '#fee2e2',
    color: '#b91c1c',
    padding: 12,
    fontSize: 13,
  },
  row: {
    padding: 16,
    borderBottomWidth: 1,
    borderBottomColor: '#e5e7eb',
  },
  rowUnread: {
    backgroundColor: '#eff6ff',
  },
  rowHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 4,
  },
  title: {
    fontSize: 16,
    fontWeight: '600',
    color: '#111827',
    flex: 1,
  },
  badge: {
    fontSize: 12,
    fontWeight: '700',
    color: '#1d4ed8',
    marginLeft: 8,
  },
  body: {
    fontSize: 14,
    color: '#374151',
    marginBottom: 4,
  },
  meta: {
    fontSize: 12,
    color: '#6b7280',
  },
});
