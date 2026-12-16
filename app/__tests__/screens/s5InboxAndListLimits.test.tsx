import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import {
  AhDashboardResponse,
  NotificationItem,
  TaskItem,
  TaskProgress,
  VolunteerDashboardResponse,
} from '../../src/api/contract';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { NotificationsApi } from '../../src/notifications/notificationsApi';
import { AhCreatedTasksScreen } from '../../src/screens/AhCreatedTasksScreen';
import { NotificationInboxScreen } from '../../src/screens/NotificationInboxScreen';
import { VolunteerTasksScreen } from '../../src/screens/VolunteerTasksScreen';

const FIRST_50_NOTE = 'Showing the first 50. More are not shown in this version.';

function notification(overrides: Partial<NotificationItem> = {}): NotificationItem {
  return {
    notification_id: 7,
    event_type: 'TASK_ASSIGNED',
    title: 'Task assigned',
    body: 'Set up the stage',
    deep_link: '/tasks/7',
    created_at: '2026-12-10T10:00:00+00:00',
    read_at: null,
    ...overrides,
  };
}

function task(overrides: Partial<TaskItem> = {}): TaskItem {
  return {
    id: 12,
    proposal_id: null,
    origin: 'MANUAL',
    task_type: 'INTERNAL',
    source_vertical_id: 1,
    responsible_vertical_id: 1,
    creator_id: 4,
    creator_role: 'AH',
    description: 'Set up the stage',
    assignment_mode: 'EXPLICIT',
    people_needed: null,
    people_needed_unlimited: false,
    cancellation: 'ACTIVE',
    version: 1,
    accepted_count: 1,
    completed_count: 0,
    my_assignment: null,
    ...overrides,
  };
}

function volunteerDashboard(
  overrides: Partial<VolunteerDashboardResponse> = {},
): VolunteerDashboardResponse {
  return {
    tasks: [task()],
    open_tasks: [task({ id: 13, description: 'Unload chairs', assignment_mode: 'OPEN' })],
    notifications: [],
    counts: { tasks: 1, open_tasks: 1, notifications: 0 },
    attention: { unread_notifications: 0, open_tasks: 1, active_tasks: 1 },
    has_more: { tasks: false, open_tasks: false, notifications: false },
    ...overrides,
  };
}

function progress(): TaskProgress {
  return { task: task(), assignees: [] };
}

function ahDashboard(overrides: Partial<AhDashboardResponse> = {}): AhDashboardResponse {
  return {
    review_queue: [],
    created_tasks: [progress()],
    volunteers: [],
    approvals: [],
    counts: { review_queue: 0, created_tasks: 1, volunteers: 0, approvals: 0 },
    attention: { pending_review: 0, approvals: 0, active_created_tasks: 1 },
    has_more: { review_queue: false, created_tasks: false, volunteers: false, approvals: false },
    ...overrides,
  };
}

function dashboardApi(overrides: Record<string, unknown> = {}): DashboardApi {
  return {
    volunteer: jest.fn(async () => volunteerDashboard()),
    ah: jest.fn(async () => ahDashboard()),
    ...overrides,
  } as unknown as DashboardApi;
}

describe('S5 notification inbox filter', () => {
  it('requests the All filter explicitly through unread_only=false', async () => {
    const api: NotificationsApi = {
      list: jest.fn(async () => ({ notifications: [] })),
      markRead: jest.fn(),
    };
    await render(
      <NotificationInboxScreen api={api} getToken={async () => 'token'} />,
    );
    await fireEvent.press(screen.getByTestId('notification-filter-all'));
    await waitFor(() => expect(api.list).toHaveBeenLastCalledWith('token', false));
  });

  it('loads All and Unread through unread_only, and keeps a read row until refresh', async () => {
    const api: NotificationsApi = {
      list: jest
        .fn()
        .mockResolvedValueOnce({
          notifications: [
            notification(),
            notification({ notification_id: 8, title: 'Already read', read_at: 'read' }),
          ],
        })
        .mockResolvedValueOnce({ notifications: [notification()] })
        .mockResolvedValueOnce({ notifications: [] }),
      markRead: jest.fn(async () => ({ notification_id: 7, read: true })),
    };
    await render(
      <NotificationInboxScreen api={api} getToken={async () => 'token'} />,
    );

    await waitFor(() => expect(screen.getByText('Already read')).toBeTruthy());
    expect(api.list).toHaveBeenNthCalledWith(1, 'token', false);
    await fireEvent.press(screen.getByTestId('notification-filter-unread'));
    await waitFor(() => expect(api.list).toHaveBeenNthCalledWith(2, 'token', true));
    expect(screen.getByText('Task assigned')).toBeTruthy();

    await fireEvent.press(screen.getByTestId('notification-item-7'));
    await waitFor(() => expect(api.markRead).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId('notification-item-7')).toBeTruthy();

    const list = screen.getByTestId('notifications-list');
    await act(async () => {
      list.props.refreshControl.props.onRefresh();
    });
    await waitFor(() => expect(screen.getByText('No notifications yet.')).toBeTruthy());
    expect(api.list).toHaveBeenNthCalledWith(3, 'token', true);
  });
});

describe('S5 first-50 notices', () => {
  it.each([
    ['myTasks', { tasks: true, open_tasks: false, notifications: false }],
    ['openTasks', { tasks: false, open_tasks: true, notifications: false }],
  ] as const)('shows the cap note when %s has more results', async (mode, hasMore) => {
    const api = dashboardApi({
      volunteer: jest.fn(async () => volunteerDashboard({ has_more: hasMore })),
    });
    await render(
      <VolunteerTasksScreen
        mode={mode}
        api={api}
        getToken={async () => 'token'}
        onSelectTask={jest.fn()}
      />,
    );
    expect(await screen.findByText(FIRST_50_NOTE)).toBeTruthy();
  });

  it('shows the cap note with Created tasks when more than 50 tasks exist', async () => {
    const api = dashboardApi({
      ah: jest.fn(async () =>
        ahDashboard({
          has_more: {
            review_queue: false,
            created_tasks: true,
            volunteers: false,
            approvals: false,
          },
        }),
      ),
    });
    await render(
      <AhCreatedTasksScreen
        api={api}
        getToken={async () => 'token'}
        onSelectTask={jest.fn()}
      />,
    );
    expect(await screen.findByText(FIRST_50_NOTE)).toBeTruthy();
  });
});
