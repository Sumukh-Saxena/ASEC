import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { FestivalApi } from '../../src/festival/festivalApi';
import {
  AhContactLookupScreen,
  FestivalAnnouncementMode,
  FestivalAnnouncementsScreen,
  FestivalHeadsDirectoryScreen,
  FestivalOverviewScreen,
  FestivalTaskCreateScreen,
  FestivalTaskListScreen,
} from '../../src/screens/FestivalScreens';

const task = {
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

const baseApi = (): FestivalApi => ({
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
  taskAssignees: jest.fn(async () => ({
    assignees: [
      { person_id: 8, name: 'Head Two', role: 'Head' },
      { person_id: 21, name: 'Coordinator One', role: 'FCO' },
    ],
  })),
  assignedTasksByMe: jest.fn(async () => ({ festival_tasks: [task] })),
  assignedTasksToMe: jest.fn(async () => ({ festival_tasks: [task] })),
  createTask: jest.fn(async () => ({ festival_task: task })),
  updateTaskStatus: jest.fn(async () => ({
    festival_task: { ...task, status: 'IN_PROGRESS' },
  })),
  cancelTask: jest.fn(async () => ({
    festival_task: { ...task, status: 'CANCELLED', cancellation_reason: null },
  })),
  publishAnnouncement: jest.fn(async () => ({ announcement, notification_count: 1 })),
  announcementFeed: jest.fn(async () => ({ announcements: [announcement] })),
  sentAnnouncements: jest.fn(async () => ({ announcements: [announcement] })),
});

const verticals = [{ id: 4, name: 'Logistics' }];
const getToken = async () => 'session-token';

describe('S5b festival screens', () => {
  it('shows aggregate festival progress without task details', async () => {
    const api = baseApi();
    render(<FestivalOverviewScreen api={api} getToken={getToken} />);
    await waitFor(() => expect(screen.getByText('Logistics')).toBeTruthy());
    expect(screen.getByText(/8 tasks/)).toBeTruthy();
    expect(screen.queryByText('Prepare the stage')).toBeNull();
  });

  it('shows the active Heads directory contact fields', async () => {
    render(<FestivalHeadsDirectoryScreen api={baseApi()} getToken={getToken} />);
    await waitFor(() => expect(screen.getByText('Head One')).toBeTruthy());
    expect(screen.getByText('+910000000001')).toBeTruthy();
  });

  it('selects one vertical before showing its AH contacts', async () => {
    const api = baseApi();
    render(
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
      render(
        <FestivalAnnouncementsScreen
          api={api}
          mode={mode}
          verticals={verticals}
          getToken={getToken}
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

  it('publishes to selected verticals or all verticals with exclusive modes', async () => {
    const api = baseApi();
    render(
      <FestivalAnnouncementsScreen
        api={api}
        mode="compose"
        verticals={verticals}
        getToken={getToken}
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

  it('lets FC cancel assigned tasks without exposing reassignment', async () => {
    const api = baseApi();
    render(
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
    render(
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
    render(
      <FestivalTaskCreateScreen
        api={api}
        getToken={getToken}
        onCreated={jest.fn()}
      />,
    );
    await fireEvent.press(await screen.findByText('Coordinator One'));
    await fireEvent.changeText(screen.getByTestId('festival-task-description'), 'Run the checkpoint');
    await fireEvent.press(screen.getByTestId('festival-task-create'));
    await waitFor(() => expect(api.createTask).toHaveBeenCalledWith(
      'session-token',
      { assignee_person_id: 21, description: 'Run the checkpoint' },
      expect.any(String),
    ));
  });
});
