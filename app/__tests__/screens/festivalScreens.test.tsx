import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import {
  FestivalTask,
  FestivalTaskAssigneesResponse,
  FestivalTaskResponse,
} from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { FestivalApi } from '../../src/festival/festivalApi';
import {
  AhContactLookupScreen,
  FestivalAnnouncementMode,
  FestivalAnnouncementsScreen,
  FestivalHeadsDirectoryScreen,
  FestivalOverviewScreen,
  FestivalTaskCreateScreen,
  FestivalTaskDetailScreen,
  FestivalTaskListScreen,
} from '../../src/screens/FestivalScreens';

const task: FestivalTask = {
  id: 30,
  assigner: { person_id: 20, name: 'Festival Chief', role: 'FC' },
  assignee: { person_id: 8, name: 'Head Two', role: 'Head' },
  description: 'Prepare the stage',
  status: 'NOT_STARTED',
  cancellation_reason: null,
  cancelled_by_person_id: null,
  cancelled_at: null,
  created_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:00:00+00:00',
};

const announcement = {
  id: 8,
  sender_person_id: 20,
  sender_name: 'Festival Chief',
  content: 'Briefing starts at 9.',
  published_at: '2026-12-14T10:00:00+00:00',
  vertical_ids: [4],
};

const baseApi = (overrides: Partial<FestivalApi> = {}): FestivalApi => ({
  overview: jest.fn(async () => ({
    verticals: [{
      vertical_id: 4,
      name: 'Logistics',
      heads: [{ person_id: 12, name: 'Head One' }],
      task_progress: { total: 8, completed: 2, in_progress: 3, not_started: 3 },
    }],
  })),
  heads: jest.fn(async () => ({
    heads: [{ person_id: 12, name: 'Head One', phone: '+910000000001', verticals: [] }],
  })),
  ahContacts: jest.fn(async () => ({
    vertical_id: 4,
    ah_contacts: [{ person_id: 13, name: 'AH One', phone: '+910000000002' }],
  })),
  taskAssignees: jest.fn(
    async (): Promise<FestivalTaskAssigneesResponse> => ({
      assignees: [
        { person_id: 8, name: 'Head Two', role: 'Head' },
        { person_id: 21, name: 'Coordinator One', role: 'FCO' },
      ],
    }),
  ),
  assignedTasksByMe: jest.fn(async () => ({ festival_tasks: [task] })),
  assignedTasksToMe: jest.fn(async () => ({ festival_tasks: [task] })),
  createTask: jest.fn(async () => ({ festival_task: task })),
  updateTaskStatus: jest.fn(
    async (): Promise<FestivalTaskResponse> => ({
      festival_task: { ...task, status: 'IN_PROGRESS' },
    }),
  ),
  cancelTask: jest.fn(
    async (): Promise<FestivalTaskResponse> => ({
      festival_task: {
        ...task,
        status: 'CANCELLED',
        cancellation_reason: null,
      },
    }),
  ),
  publishAnnouncement: jest.fn(async () => ({ announcement, notification_count: 1 })),
  announcementFeed: jest.fn(async () => ({ announcements: [announcement] })),
  sentAnnouncements: jest.fn(async () => ({ announcements: [announcement] })),
  ...overrides,
});

const verticals = [{ id: 4, name: 'Logistics' }];
const getToken = async () => 'session-token';

describe('S5b festival screens', () => {
  it('shows aggregate festival progress without task details', async () => {
    const api = baseApi();
    await render(<FestivalOverviewScreen api={api} getToken={getToken} />);
    await waitFor(() => expect(screen.getByText('Logistics')).toBeTruthy());
    expect(screen.getByText(/8 tasks/)).toBeTruthy();
    expect(screen.queryByText('Prepare the stage')).toBeNull();
  });

  it('shows the active Heads directory contact fields', async () => {
    await render(<FestivalHeadsDirectoryScreen api={baseApi()} getToken={getToken} />);
    await waitFor(() => expect(screen.getByText('Head One')).toBeTruthy());
    expect(screen.getByText('+910000000001')).toBeTruthy();
  });

  it('selects one vertical before showing its AH contacts', async () => {
    const api = baseApi();
    await render(
      <AhContactLookupScreen api={api} verticals={verticals} getToken={getToken} />,
    );
    await fireEvent.press(screen.getByText('Logistics'));
    await waitFor(() => expect(screen.getByText('+910000000002')).toBeTruthy());
    expect(api.ahContacts).toHaveBeenCalledWith('session-token', 4);
  });

  it.each<FestivalAnnouncementMode>(['feed', 'sent'])(
    'shows announcements in %s mode',
    async (mode) => {
      const api = baseApi();
      await render(
        <FestivalAnnouncementsScreen
          api={api}
          mode={mode}
          verticals={verticals}
          getToken={getToken}
          canManage
        />,
      );
      await waitFor(() => expect(screen.getByText(announcement.content)).toBeTruthy());
      expect(
        mode === 'feed'
          ? api.announcementFeed
          : api.sentAnnouncements,
      ).toHaveBeenCalledWith('session-token');
    },
  );

  it('offers compose and sent entry points in the feed only when management is allowed', async () => {
    const onOpenCompose = jest.fn();
    const onOpenSent = jest.fn();
    const api = baseApi();
    const { unmount } = await render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="feed"
        verticals={verticals}
        getToken={getToken}
        canManage
        onOpenCompose={onOpenCompose}
        onOpenSent={onOpenSent}
      />,
    );
    await waitFor(() => expect(screen.getByText(announcement.content)).toBeTruthy());

    await fireEvent.press(screen.getByText('Compose announcement'));
    await fireEvent.press(screen.getByText('Sent announcements'));
    expect(onOpenCompose).toHaveBeenCalledTimes(1);
    expect(onOpenSent).toHaveBeenCalledTimes(1);
    await unmount();

    await render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="feed"
        verticals={verticals}
        getToken={getToken}
      />,
    );
    await waitFor(() => expect(screen.getByText(announcement.content)).toBeTruthy());
    expect(screen.queryByText('Compose announcement')).toBeNull();
    expect(screen.queryByText('Sent announcements')).toBeNull();
  });

  it('publishes to selected verticals or all verticals with exclusive modes', async () => {
    const api = baseApi();
    await render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="compose"
        verticals={verticals}
        getToken={getToken}
        canManage
      />,
    );
    await fireEvent.changeText(screen.getByTestId('announcement-content'), 'Briefing at 9');
    await fireEvent.press(screen.getByText('Logistics'));
    await fireEvent.press(screen.getByTestId('announcement-publish'));
    await waitFor(() => expect(api.publishAnnouncement).toHaveBeenCalledWith(
      'session-token',
      { content: 'Briefing at 9', vertical_ids: [4], all_verticals: false },
      expect.any(String),
    ));
  });

  it('calls onPublished after compose success and reloads sent announcements when refreshKey changes', async () => {
    const api = baseApi();
    const onPublished = jest.fn();
    await render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="compose"
        verticals={verticals}
        getToken={getToken}
        canManage
        onPublished={onPublished}
      />,
    );
    await fireEvent.changeText(
      screen.getByTestId('announcement-content'),
      'FCO Logistics update',
    );
    await fireEvent.press(screen.getByText('Logistics'));
    await fireEvent.press(screen.getByTestId('announcement-publish'));
    await waitFor(() => expect(onPublished).toHaveBeenCalledTimes(1));

    const sentRender = await render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="sent"
        verticals={verticals}
        getToken={getToken}
        canManage
        refreshKey={0}
      />,
    );
    await waitFor(() => expect(api.sentAnnouncements).toHaveBeenCalledTimes(1));
    await sentRender.rerender(
      <FestivalAnnouncementsScreen
        api={api}
        mode="sent"
        verticals={verticals}
        getToken={getToken}
        canManage
        refreshKey={1}
      />,
    );
    await waitFor(() => expect(api.sentAnnouncements).toHaveBeenCalledTimes(2));
  });

  it('opens a Head vertical AH contacts only on explicit tap', async () => {
    const api = baseApi({
      heads: jest.fn(async () => ({
        heads: [
          {
            person_id: 12,
            name: 'Head One',
            phone: '+910000000001',
            verticals: [{ vertical_id: 4, name: 'Logistics' }],
          },
        ],
      })),
    });
    const onSelectVerticalAhContacts = jest.fn();
    await render(
      <FestivalHeadsDirectoryScreen
        api={api}
        getToken={getToken}
        onSelectVerticalAhContacts={onSelectVerticalAhContacts}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('head-ah-contacts-12-4')).toBeTruthy(),
    );
    expect(onSelectVerticalAhContacts).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('head-ah-contacts-12-4'));
    expect(onSelectVerticalAhContacts).toHaveBeenCalledWith(4);
  });

  it('lets FC cancel assigned tasks without exposing reassignment', async () => {
    const api = baseApi();
    await render(
      <FestivalTaskListScreen
        api={api}
        mode="assignedByMe"
        getToken={getToken}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(screen.queryByText(/reassign/i)).toBeNull();
    await fireEvent.press(screen.getByTestId('festival-task-cancel-30'));
    await waitFor(() => expect(api.cancelTask).toHaveBeenCalledWith(
      'session-token', 30, {}, expect.any(String),
    ));
  });

  it('lets the assigned Head/FCO advance status without a reassign action', async () => {
    const api = baseApi();
    await render(
      <FestivalTaskListScreen
        api={api}
        mode="assignedToMe"
        getToken={getToken}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('festival-task-status-30'));
    await waitFor(() => expect(api.updateTaskStatus).toHaveBeenCalledWith(
      'session-token', 30, { status: 'IN_PROGRESS' }, expect.any(String),
    ));
    expect(screen.queryByText(/reassign/i)).toBeNull();
  });

  it('creates a festival task for a selected active Head or FCO', async () => {
    const api = baseApi();
    await render(
      <FestivalTaskCreateScreen
        api={api}
        getToken={getToken}
        onCreated={jest.fn()}
      />,
    );
    await fireEvent.press(await screen.findByText('Coordinator One (FCO)'));
    await fireEvent.changeText(screen.getByTestId('festival-task-description'), 'Run the checkpoint');
    await fireEvent.press(screen.getByTestId('festival-task-create'));
    await waitFor(() => expect(api.createTask).toHaveBeenCalledWith(
      'session-token',
      { assignee_person_id: 21, description: 'Run the checkpoint' },
      expect.any(String),
    ));
  });

  it('publishes to all verticals only when that exclusive choice is selected', async () => {
    const api = baseApi();
    await render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="compose"
        verticals={verticals}
        getToken={getToken}
        canManage
      />,
    );
    await fireEvent.changeText(
      screen.getByTestId('announcement-content'),
      'Whole festival briefing',
    );
    await fireEvent.press(screen.getByText('All verticals'));
    expect(screen.getByText('✓ All verticals')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('announcement-publish'));
    await waitFor(() => expect(api.publishAnnouncement).toHaveBeenCalledWith(
      'session-token',
      { content: 'Whole festival briefing', vertical_ids: null, all_verticals: true },
      expect.any(String),
    ));
  });

  it('keeps compose controls away from a non-publisher', async () => {
    const api = baseApi();
    await render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="compose"
        verticals={verticals}
        getToken={getToken}
      />,
    );
    expect(screen.queryByTestId('announcement-publish')).toBeNull();
    expect(
      screen.getByText('Only FCs and FCOs can publish announcements.'),
    ).toBeTruthy();
    expect(api.publishAnnouncement).not.toHaveBeenCalled();
  });

  it('separates the FC cancel control from the assignee status control', async () => {
    const api = baseApi();
    await render(
      <FestivalTaskListScreen
        api={api}
        mode="assignedToMe"
        getToken={getToken}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(screen.queryByTestId('festival-task-cancel-30')).toBeNull();
    expect(screen.getByTestId('festival-task-status-30')).toBeTruthy();
  });

  it('opens one task detail from the assigned list without a reassignment action', async () => {
    const onOpenTask = jest.fn();
    const api = baseApi();
    await render(
      <FestivalTaskListScreen
        api={api}
        mode="assignedByMe"
        getToken={getToken}
        onOpenTask={onOpenTask}
      />,
    );
    await fireEvent.press(await screen.findByTestId('festival-task-row-30'));
    expect(onOpenTask).toHaveBeenCalledWith(30);
    expect(screen.queryByText(/reassign/i)).toBeNull();
  });

  it('shows the recorded task detail and cancels with an optional reason', async () => {
    const api = baseApi();
    await render(
      <FestivalTaskDetailScreen
        api={api}
        mode="assignedByMe"
        taskId={30}
        getToken={getToken}
        onBack={jest.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(screen.getByText('Status: NOT_STARTED')).toBeTruthy();
    expect(screen.getByText('Assigned by: Festival Chief')).toBeTruthy();
    expect(screen.getByText('Assigned to: Head Two')).toBeTruthy();
    await fireEvent.changeText(
      screen.getByTestId('festival-task-cancel-reason'),
      'Schedule changed',
    );
    await fireEvent.press(screen.getByTestId('festival-task-cancel-30'));
    await waitFor(() => expect(api.cancelTask).toHaveBeenCalledWith(
      'session-token', 30, { reason: 'Schedule changed' }, expect.any(String),
    ));
    expect(screen.queryByText(/reassign/i)).toBeNull();
  });

  it('shows a cancelled task and its reason to the assignee without controls', async () => {
    const cancelled: FestivalTask = {
      ...task,
      status: 'CANCELLED',
      cancellation_reason: 'Venue closed',
      cancelled_by_person_id: 20,
      cancelled_at: '2026-12-14T11:00:00+00:00',
    };
    const api = baseApi({
      assignedTasksToMe: jest.fn(async () => ({
        festival_tasks: [cancelled],
      })),
    });
    await render(
      <FestivalTaskDetailScreen
        api={api}
        mode="assignedToMe"
        taskId={30}
        getToken={getToken}
        onBack={jest.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByText(/Venue closed/)).toBeTruthy());
    expect(screen.getByText('Status: CANCELLED')).toBeTruthy();
    expect(screen.queryByTestId('festival-task-status-30')).toBeNull();
    expect(screen.queryByTestId('festival-task-cancel-30')).toBeNull();
  });

  it('publishes an announcement once on double tap and reuses the idempotency key on retry', async () => {
    let attempt = 0;
    let resolveSecond!: (value: {
      announcement: typeof announcement;
      notification_count: number;
    }) => void;
    const keys: string[] = [];
    const api = baseApi({
      publishAnnouncement: jest.fn((_token, _body, key: string) => {
        keys.push(key);
        attempt += 1;
        if (attempt === 1) {
          return Promise.reject(new ApiError('network'));
        }
        return new Promise((resolve) => {
          resolveSecond = resolve;
        });
      }),
    });
    const onPublished = jest.fn();
    await render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="compose"
        verticals={verticals}
        getToken={getToken}
        canManage
        onPublished={onPublished}
      />,
    );
    await fireEvent.changeText(
      screen.getByTestId('announcement-content'),
      'Briefing at 9',
    );
    await fireEvent.press(screen.getByText('Logistics'));
    await fireEvent.press(screen.getByTestId('announcement-publish'));
    await waitFor(() =>
      expect(screen.getByText('Could not publish the announcement.')).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('announcement-publish'));
    await fireEvent.press(screen.getByTestId('announcement-publish'));
    expect(api.publishAnnouncement).toHaveBeenCalledTimes(2);
    expect(keys[1]).toBe(keys[0]);
    await act(async () => {
      resolveSecond({ announcement, notification_count: 1 });
    });
    await waitFor(() => expect(onPublished).toHaveBeenCalledTimes(1));
    expect(screen.getByText('Announcement sent')).toBeTruthy();
  });

  it('cancels a festival task once on double tap and reuses the idempotency key on retry', async () => {
    let attempt = 0;
    let resolveSecond!: (value: FestivalTaskResponse) => void;
    const keys: string[] = [];
    const api = baseApi({
      cancelTask: jest.fn((_token, _id, _body, key: string) => {
        keys.push(key);
        attempt += 1;
        if (attempt === 1) {
          return Promise.reject(new ApiError('network'));
        }
        return new Promise((resolve) => {
          resolveSecond = resolve;
        });
      }),
    });
    await render(
      <FestivalTaskListScreen
        api={api}
        mode="assignedByMe"
        getToken={getToken}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('festival-task-cancel-30'));
    await waitFor(() =>
      expect(screen.getByText('Could not cancel the task.')).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('festival-task-cancel-30'));
    await fireEvent.press(screen.getByTestId('festival-task-cancel-30'));
    expect(api.cancelTask).toHaveBeenCalledTimes(2);
    expect(keys[1]).toBe(keys[0]);
    await act(async () => {
      resolveSecond({ festival_task: { ...task, status: 'CANCELLED' } });
    });
    await waitFor(() => expect(api.assignedTasksByMe).toHaveBeenCalledTimes(2));
  });

  it('advances a festival task once on double tap and reuses the idempotency key on retry', async () => {
    let attempt = 0;
    let resolveSecond!: (value: FestivalTaskResponse) => void;
    const keys: string[] = [];
    const api = baseApi({
      updateTaskStatus: jest.fn((_token, _id, _body, key: string) => {
        keys.push(key);
        attempt += 1;
        if (attempt === 1) {
          return Promise.reject(new ApiError('network'));
        }
        return new Promise((resolve) => {
          resolveSecond = resolve;
        });
      }),
    });
    await render(
      <FestivalTaskDetailScreen
        api={api}
        mode="assignedToMe"
        taskId={30}
        getToken={getToken}
        onBack={jest.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('festival-task-status-30'));
    await waitFor(() =>
      expect(screen.getByText('Could not update the task.')).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('festival-task-status-30'));
    await fireEvent.press(screen.getByTestId('festival-task-status-30'));
    expect(api.updateTaskStatus).toHaveBeenCalledTimes(2);
    expect(keys[1]).toBe(keys[0]);
    await act(async () => {
      resolveSecond({ festival_task: { ...task, status: 'IN_PROGRESS' } });
    });
    await waitFor(() => expect(api.assignedTasksToMe).toHaveBeenCalledTimes(2));
  });

  it('creates one festival task on double tap and reuses the idempotency key on retry', async () => {
    let attempt = 0;
    let resolveSecond!: (value: FestivalTaskResponse) => void;
    const keys: string[] = [];
    const api = baseApi({
      createTask: jest.fn((_token, _body, key: string) => {
        keys.push(key);
        attempt += 1;
        if (attempt === 1) {
          return Promise.reject(new ApiError('network'));
        }
        return new Promise((resolve) => {
          resolveSecond = resolve;
        });
      }),
    });
    const onCreated = jest.fn();
    await render(
      <FestivalTaskCreateScreen
        api={api}
        getToken={getToken}
        onCreated={onCreated}
      />,
    );
    await fireEvent.press(await screen.findByText('Coordinator One (FCO)'));
    await fireEvent.changeText(
      screen.getByTestId('festival-task-description'),
      'Run the checkpoint',
    );
    await fireEvent.press(screen.getByTestId('festival-task-create'));
    await waitFor(() =>
      expect(screen.getByText('Could not assign the task.')).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('festival-task-create'));
    await fireEvent.press(screen.getByTestId('festival-task-create'));
    expect(api.createTask).toHaveBeenCalledTimes(2);
    expect(keys[1]).toBe(keys[0]);
    await act(async () => {
      resolveSecond({ festival_task: task });
    });
    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
  });
});
