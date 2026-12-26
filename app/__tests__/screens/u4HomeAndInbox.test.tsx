import React from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react-native';
import { ApiError } from '../../src/api/errors';
import { NotificationItem } from '../../src/api/contract';
import { NotificationsApi } from '../../src/notifications/notificationsApi';
import {
  canNavigateLegacyWorkScreens,
  getRoleHomeConfig,
  normalizeRole,
  ROLE_LABELS,
} from '../../src/roles/roleConfig';
import { HomeScreen } from '../../src/screens/HomeScreen';
import { NotificationInboxScreen } from '../../src/screens/NotificationInboxScreen';
import { ScreenState } from '../../src/screens/ScreenState';

function makeNotification(
  overrides: Partial<NotificationItem> = {},
): NotificationItem {
  return {
    notification_id: 1,
    event_type: 'TASK_ASSIGNED',
    title: 'Task assigned',
    body: 'Set up mics',
    deep_link: '/tasks/1',
    created_at: '2026-12-09T10:00:00+00:00',
    read_at: null,
    ...overrides,
  };
}

describe('U4 role mapping and HomeScreen', () => {
  it('uses one role mapping for all six roles with unified work actions for leadership', () => {
    expect(Object.keys(ROLE_LABELS).sort()).toEqual([
      'admin',
      'ah',
      'fc',
      'fco',
      'head',
      'volunteer',
    ]);
    expect(getRoleHomeConfig('Volunteer').actions).toEqual([
      'myTasks',
      'openTasks',
      'announcements',
      'notifications',
      'settings',
    ]);
    expect(getRoleHomeConfig('AH').actions).toEqual([
      'myTasks',
      'createdTasks',
      'delegatedTasks',
      'createTask',
      'approvals',
      'team',
      'announcements',
      'notifications',
      'settings',
    ]);
    expect(getRoleHomeConfig('Head').actions).toEqual([
      'myTasks',
      'createdTasks',
      'delegatedTasks',
      'verticalOverview',
      'createTask',
      'approvals',
      'team',
      'announcements',
      'notifications',
      'settings',
    ]);
    expect(getRoleHomeConfig('Admin').actions).toEqual([
      'adminDashboard',
      'announcements',
      'notifications',
      'settings',
    ]);
    expect(getRoleHomeConfig('FC').roleKey).toBe('fc');
    expect(getRoleHomeConfig('FCO').roleKey).toBe('fco');
    expect(getRoleHomeConfig(' FCO ').label).toBe('FCO');
    expect(normalizeRole(' fc ')).toBe('fc');
    expect(normalizeRole('unknown')).toBeNull();
    expect(canNavigateLegacyWorkScreens('FC')).toBe(false);
    expect(canNavigateLegacyWorkScreens('FCO')).toBe(false);
    expect(canNavigateLegacyWorkScreens('Volunteer')).toBe(true);
    expect(canNavigateLegacyWorkScreens('Admin')).toBe(true);
    expect(canNavigateLegacyWorkScreens('unknown')).toBe(false);
  });

  it('offers canonical work and role-scoped coordination actions', () => {
    expect(getRoleHomeConfig('FC').actions).toEqual([
      'createTask', 'myTasks', 'createdTasks', 'delegatedTasks', 'team', 'festivalOverview', 'announcements',
      'notifications', 'settings',
    ]);
    expect(getRoleHomeConfig('FCO').actions).toEqual([
      'approvals', 'escalations', 'myTasks', 'createdTasks', 'delegatedTasks',
      'team', 'announcements', 'coordination', 'festivalOverview',
      'notifications', 'settings',
    ]);
    expect(getRoleHomeConfig('Head').actions).toContain('delegatedTasks');
    expect(getRoleHomeConfig('Head').actions).toContain('announcements');
    expect(getRoleHomeConfig('Volunteer').actions).toContain('announcements');
    expect(getRoleHomeConfig('AH').actions).toContain('announcements');
    expect(getRoleHomeConfig('Admin').actions).toContain('announcements');
    expect(getRoleHomeConfig('FCO').actions).toContain('approvals');
    expect(getRoleHomeConfig('FCO').actions).toContain('createdTasks');
    expect(getRoleHomeConfig('FC').actions).toContain('myTasks');
    expect(getRoleHomeConfig('FC').actions).not.toContain('ahContacts');
    expect(getRoleHomeConfig('FC').actions).not.toContain('coordination');
    expect(getRoleHomeConfig('FC').actions).not.toContain('approvals');
    expect(getRoleHomeConfig('FC').actions).not.toContain('escalations');
    expect(getRoleHomeConfig('FCO').actions).not.toContain('festivalTasks');
    expect(getRoleHomeConfig('Head').actions).not.toContain('festivalTasks');
  });

  it('renders Volunteer home actions and unread count on Notifications button', async () => {
    const onMyTasks = jest.fn();
    const onOpenTasks = jest.fn();
    const onNotifications = jest.fn();

    await render(
      <HomeScreen
        me={{ id: 7, name: 'Vol One', role: 'Volunteer', vertical_ids: [1] }}
        onSignOut={jest.fn()}
        unreadCount={3}
        onOpenMyTasks={onMyTasks}
        onOpenOpenTasks={onOpenTasks}
        onOpenNotifications={onNotifications}
      />,
    );

    await fireEvent.press(screen.getByText('My tasks'));
    await fireEvent.press(screen.getByText('Open tasks'));
    await fireEvent.press(screen.getByText('Notifications (3)'));

    expect(onMyTasks).toHaveBeenCalledTimes(1);
    expect(onOpenTasks).toHaveBeenCalledTimes(1);
    expect(onNotifications).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Created tasks')).toBeNull();
    expect(screen.queryByText('Create task')).toBeNull();
  });

  it('renders AH home actions', async () => {
    const onCreatedTasks = jest.fn();
    const onCreateTask = jest.fn();
    const onNotifications = jest.fn();
    const onTeam = jest.fn();

    await render(
      <HomeScreen
        me={{ id: 4, name: 'AH One', role: 'AH', vertical_ids: [1] }}
        onSignOut={jest.fn()}
        unreadCount={0}
        onOpenCreatedTasks={onCreatedTasks}
        onOpenCreateTask={onCreateTask}
        onOpenNotifications={onNotifications}
        onOpenTeam={onTeam}
      />,
    );

    await fireEvent.press(screen.getByText('Created tasks'));
    await fireEvent.press(screen.getByText('Create task'));
    await fireEvent.press(screen.getByText('Notifications'));
    await fireEvent.press(screen.getByText('My team'));

    expect(onCreatedTasks).toHaveBeenCalledTimes(1);
    expect(onCreateTask).toHaveBeenCalledTimes(1);
    expect(onNotifications).toHaveBeenCalledTimes(1);
    expect(onTeam).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('My tasks')).toBeNull();
    expect(screen.queryByText('Open tasks')).toBeNull();
  });

  it('renders Head home with overview, approvals, notifications and Sign out', async () => {
    const onOverview = jest.fn();
    const onApprovals = jest.fn();
    const onNotifications = jest.fn();
    const onSignOut = jest.fn();
    const onTeam = jest.fn();

    await render(
      <HomeScreen
        me={{ id: 1, name: 'Lead', role: 'Head', vertical_ids: [1] }}
        onSignOut={onSignOut}
        onOpenVerticalOverview={onOverview}
        onOpenApprovals={onApprovals}
        onOpenNotifications={onNotifications}
        onOpenTeam={onTeam}
      />,
    );
    expect(screen.queryByText(/not in this version/i)).toBeNull();
    await fireEvent.press(screen.getByText('Vertical overview'));
    await fireEvent.press(screen.getByText('Approvals'));
    await fireEvent.press(screen.getByText('My team'));
    await fireEvent.press(screen.getByText('Notifications'));
    await fireEvent.press(screen.getByText('Sign out'));
    expect(onOverview).toHaveBeenCalledTimes(1);
    expect(onApprovals).toHaveBeenCalledTimes(1);
    expect(onNotifications).toHaveBeenCalledTimes(1);
    expect(onTeam).toHaveBeenCalledTimes(1);
    expect(onSignOut).toHaveBeenCalledTimes(1);
  });

  it('renders Admin home with Notifications, unsupported note, and Sign out', async () => {
      const role = 'Admin';
      const onAdminDashboard = jest.fn();
      const onNotifications = jest.fn();
      const onSignOut = jest.fn();

      await render(
        <HomeScreen
          me={{ id: 1, name: 'Lead', role, vertical_ids: [1] }}
          onSignOut={onSignOut}
          onOpenAdminDashboard={onAdminDashboard}
          onOpenNotifications={onNotifications}
        />,
      );

      expect(screen.getByText(/not in this version/i)).toBeTruthy();
      await fireEvent.press(screen.getByText('Admin dashboard'));
      await fireEvent.press(screen.getByText('Notifications'));
      await fireEvent.press(screen.getByText('Sign out'));
      expect(onAdminDashboard).toHaveBeenCalledTimes(1);
      expect(onNotifications).toHaveBeenCalledTimes(1);
      expect(onSignOut).toHaveBeenCalledTimes(1);
  });
});

describe('U4 shared ScreenState', () => {
  it('renders loading and empty states', async () => {
    const { rerender } = await render(<ScreenState status="loading" />);
    expect(screen.getByText('Loading...')).toBeTruthy();

    await rerender(<ScreenState status="empty" emptyMessage="No items yet." />);
    expect(screen.getByText('No items yet.')).toBeTruthy();
  });

  it('shows Retry for offline/network errors and invokes onRetry', async () => {
    const onRetry = jest.fn();
    await render(
      <ScreenState
        status="error"
        error={new ApiError('network')}
        onRetry={onRetry}
      />,
    );

    expect(
      screen.getByText(
        'Could not reach the server. Check your connection and try again.',
      ),
    ).toBeTruthy();
    await fireEvent.press(screen.getByText('Retry'));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('does NOT show Retry for FORBIDDEN or session-expired errors', async () => {
    const onRetry = jest.fn();
    const { rerender } = await render(
      <ScreenState
        status="error"
        error={new ApiError('forbidden', 403, 'FORBIDDEN')}
        onRetry={onRetry}
      />,
    );

    expect(
      screen.getByText('You do not have permission to do that.'),
    ).toBeTruthy();
    expect(screen.queryByText('Retry')).toBeNull();

    await rerender(
      <ScreenState
        status="error"
        error={new ApiError('unauthorized', 401, 'UNAUTHENTICATED')}
        onRetry={onRetry}
      />,
    );
    expect(screen.getByText(/session expired/i)).toBeTruthy();
    expect(screen.queryByText('Retry')).toBeNull();
  });
});

describe('U4 NotificationInboxScreen (and APP_SCREENS.md controls)', () => {
  it('loads notifications, shows unread marker, and handles empty state', async () => {
    const api: NotificationsApi = {
      list: jest.fn(async () => ({ notifications: [] })),
      markRead: jest.fn(),
    };

    await render(
      <NotificationInboxScreen
        api={api}
        getToken={async () => 'tok'}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('No notifications yet.')).toBeTruthy();
    });
    expect(api.list).toHaveBeenCalledWith('tok', false);
  });

  it('marks unread notification read on tap, prevents double-tap duplicate request, and reuses key on retry', async () => {
    let resolveFirst!: (val: { notification_id: number; read: boolean }) => void;
    let callCount = 0;
    const keys: string[] = [];

    const api: NotificationsApi = {
      list: jest.fn(async () => ({
        notifications: [
          makeNotification({ notification_id: 42, read_at: null }),
          makeNotification({
            notification_id: 43,
            title: 'Already read',
            read_at: '2026-12-09T11:00:00+00:00',
          }),
        ],
      })),
      markRead: jest.fn(async (_tok, _id, key) => {
        callCount += 1;
        keys.push(key);
        if (callCount === 1) {
          return new Promise((resolve) => {
            resolveFirst = resolve;
          });
        }
        return { notification_id: 42, read: true };
      }),
    };

    await render(
      <NotificationInboxScreen
        api={api}
        getToken={async () => 'tok'}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Task assigned')).toBeTruthy();
    });
    const item = screen.getByTestId('notification-item-42');
    expect(within(item).getByText('Unread')).toBeTruthy();

    // Double tap while in flight -> only 1 request sent
    await fireEvent.press(item);
    await fireEvent.press(item);
    expect(api.markRead).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFirst({ notification_id: 42, read: true });
    });

    await waitFor(() => {
      expect(screen.getByTestId('notification-item-42')).toBeTruthy();
      expect(within(screen.getByTestId('notification-item-42')).queryByText('Unread')).toBeNull();
    });
  });

  it('reuses the exact same idempotency key when retrying a failed mark-read', async () => {
    let attempt = 0;
    const keys: string[] = [];
    const api: NotificationsApi = {
      list: jest.fn(async () => ({
        notifications: [makeNotification({ notification_id: 55, read_at: null })],
      })),
      markRead: jest.fn(async (_tok, _id, key) => {
        attempt += 1;
        keys.push(key);
        if (attempt === 1) {
          throw new ApiError('network');
        }
        return { notification_id: 55, read: true };
      }),
    };

    await render(
      <NotificationInboxScreen
        api={api}
        getToken={async () => 'tok'}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId('notification-item-55')).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId('notification-item-55'));
    await waitFor(() => {
      expect(
        screen.getByText(
          'Could not reach the server. Check your connection and try again.',
        ),
      ).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId('notification-item-55'));
    await waitFor(() => {
      expect(within(screen.getByTestId('notification-item-55')).queryByText('Unread')).toBeNull();
    });
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it('supports pull-to-refresh on the notification list', async () => {
    const api: NotificationsApi = {
      list: jest
        .fn()
        .mockResolvedValueOnce({
          notifications: [makeNotification({ notification_id: 1, title: 'First' })],
        })
        .mockResolvedValueOnce({
          notifications: [makeNotification({ notification_id: 2, title: 'Refreshed' })],
        }),
      markRead: jest.fn(),
    };

    await render(
      <NotificationInboxScreen
        api={api}
        getToken={async () => 'tok'}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('First')).toBeTruthy();
    });

    const list = screen.getByTestId('notifications-list');
    await act(async () => {
      list.props.refreshControl.props.onRefresh();
    });

    await waitFor(() => {
      expect(screen.getByText('Refreshed')).toBeTruthy();
    });
    expect(api.list).toHaveBeenCalledTimes(2);
  });

  it('marks an inbox task notification read and routes using the push intent parser', async () => {
    const api: NotificationsApi = {
      list: jest.fn(async () => ({ notifications: [makeNotification()] })),
      markRead: jest.fn(async () => ({ notification_id: 1, read: true })),
    };
    const onOpenIntent = jest.fn();
    await render(<NotificationInboxScreen api={api} getToken={async () => 'tok'} onOpenIntent={onOpenIntent} />);
    await waitFor(() => expect(screen.getByTestId('notification-item-1')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('notification-item-1'));
    await waitFor(() => expect(onOpenIntent).toHaveBeenCalledWith({ kind: 'task', taskId: 1 }));
    expect(api.markRead).toHaveBeenCalledTimes(1);
  });

  it.each([
    [{ event_type: 'ANNOUNCEMENT', deep_link: null }],
    [{ event_type: 'CROSS_VERTICAL_DECISION', deep_link: null }],
    [{ event_type: 'PROPOSAL_READY', deep_link: '/review/1' }],
    [{ event_type: 'TASK_ASSIGNED', deep_link: '/tasks/bad' }],
  ])('marks non-routable inbox notifications read without navigation: %p', async (override) => {
    const api: NotificationsApi = {
      list: jest.fn(async () => ({ notifications: [makeNotification(override)] })),
      markRead: jest.fn(async () => ({ notification_id: 1, read: true })),
    };
    const onOpenIntent = jest.fn();
    await render(<NotificationInboxScreen api={api} getToken={async () => 'tok'} onOpenIntent={onOpenIntent} />);
    await waitFor(() => expect(screen.getByTestId('notification-item-1')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('notification-item-1'));
    await waitFor(() => expect(api.markRead).toHaveBeenCalledTimes(1));
    expect(onOpenIntent).not.toHaveBeenCalled();
  });
});
