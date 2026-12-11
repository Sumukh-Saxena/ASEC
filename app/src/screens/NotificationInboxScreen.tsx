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
import { parsePushDeepLink, PushRouteIntent } from '../push/deepLink';
import { messageForApiError, NO_NOTIFICATIONS_MESSAGE } from './messages';
import { ScreenState } from './ScreenState';

export interface NotificationInboxScreenProps {
  api: NotificationsApi;
  getToken: () => Promise<string | null>;
  onUnreadCountChange?: (count: number) => void;
  bannerMessage?: string | null;
  onOpenIntent?: (intent: PushRouteIntent) => void;
}

export function NotificationInboxScreen({
  api,
  getToken,
  onUnreadCountChange,
  bannerMessage,
  onOpenIntent,
}: NotificationInboxScreenProps) {
  const [filter, setFilter] = useState<'all' | 'unread'>('all');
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
        const res = await api.list(token, filter === 'unread');
        setItems(res.notifications);
        updateUnread(res.notifications);
      } catch (error) {
        setLoadError(error);
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [api, filter, getToken, updateUnread],
  );

  useEffect(() => {
    load(false).catch(() => undefined);
  }, [load]);

  const handlePress = async (item: NotificationItem) => {
    if (inFlightRef.current.has(item.notification_id)) {
      return;
    }
    inFlightRef.current.add(item.notification_id);
    setActionError(null);

    try {
      if (item.read_at === null) {
        let key = keysRef.current.get(item.notification_id);
        if (!key) {
          key = newIdempotencyKey();
          keysRef.current.set(item.notification_id, key);
        }
        const token = await getToken();
        if (!token) throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
        await api.markRead(token, item.notification_id, key);
        keysRef.current.delete(item.notification_id);
        setItems((prev) => {
          const next = prev.map((n) => n.notification_id === item.notification_id ? { ...n, read_at: n.read_at ?? 'read' } : n);
          updateUnread(next); return next;
        });
      }
      // The inbox never opens proposal review; all other recognized destinations
      // use the same parser and dispatcher as push taps.
      const intent = item.event_type === 'PROPOSAL_READY'
        ? { kind: 'inbox' as const }
        : parsePushDeepLink(item.deep_link);
      if (intent.kind !== 'inbox') onOpenIntent?.(intent);
    } catch (error) {
      setActionError(messageForApiError(error));
    } finally {
      inFlightRef.current.delete(item.notification_id);
    }
  };

  return (
    <View style={styles.container}>
      {bannerMessage ? <Text style={styles.banner}>{bannerMessage}</Text> : null}
      {actionError ? <Text style={styles.actionError}>{actionError}</Text> : null}
      {loadError && items.length > 0 ? (
        <Text style={styles.actionError}>{messageForApiError(loadError)}</Text>
      ) : null}
      <View accessibilityRole="tablist" style={styles.filters}>
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ selected: filter === 'all' }}
          onPress={() => setFilter('all')}
          style={[styles.filter, filter === 'all' ? styles.filterSelected : null]}
          testID="notification-filter-all"
        >
          <Text style={[styles.filterText, filter === 'all' ? styles.filterTextSelected : null]}>
            All
          </Text>
        </Pressable>
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ selected: filter === 'unread' }}
          onPress={() => setFilter('unread')}
          style={[styles.filter, filter === 'unread' ? styles.filterSelected : null]}
          testID="notification-filter-unread"
        >
          <Text style={[styles.filterText, filter === 'unread' ? styles.filterTextSelected : null]}>
            Unread
          </Text>
        </Pressable>
      </View>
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
        ListEmptyComponent={
          loading ? (
            <ScreenState status="loading" />
          ) : loadError ? (
            <ScreenState
              status="error"
              error={loadError}
              onRetry={() => load(false).catch(() => undefined)}
            />
          ) : (
            <ScreenState status="empty" emptyMessage={NO_NOTIFICATIONS_MESSAGE} />
          )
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
  filters: {
    flexDirection: 'row',
    gap: 8,
    paddingHorizontal: 16,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: '#e5e7eb',
  },
  filter: {
    borderRadius: 16,
    paddingVertical: 7,
    paddingHorizontal: 14,
    backgroundColor: '#f3f4f6',
  },
  filterSelected: { backgroundColor: '#1d4ed8' },
  filterText: { color: '#374151', fontWeight: '600' },
  filterTextSelected: { color: '#ffffff' },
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
