import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react-native';

jest.mock('@react-navigation/native', () => {
  const ReactLib = require('react');
  return {
    NavigationContainer: ({ children }: { children: React.ReactNode }) =>
      ReactLib.createElement(ReactLib.Fragment, null, children),
    useNavigationContainerRef: () => ({
      isReady: () => true,
      navigate: jest.fn(),
    }),
  };
});

jest.mock('@react-navigation/native-stack', () => {
  const ReactLib: typeof import('react') = require('react');
  const collectScreens = (node: unknown): Array<Record<string, unknown>> => {
    if (!node) {
      return [];
    }
    if (Array.isArray(node)) {
      return node.flatMap(collectScreens);
    }
    if (!ReactLib.isValidElement(node)) {
      return [];
    }
    const element = node as { type?: unknown; props: Record<string, unknown> };
    if (element.type === ReactLib.Fragment) {
      return collectScreens(element.props.children);
    }
    return [element.props];
  };
  return {
    createNativeStackNavigator: () => {
      let changeScreen: ((next: { name: string; params?: unknown }) => void) | null =
        null;
      const navigation = {
        navigate: (name: string, params?: unknown) =>
          changeScreen?.({ name, params }),
        goBack: jest.fn(),
        replace: jest.fn(),
      };
      const Screen = () => null;
      const Navigator = ({ children }: { children: React.ReactNode }) => {
        const [active, setActive] = ReactLib.useState(
          { name: 'Home' } as { name: string; params?: unknown },
        );
        changeScreen = setActive;
        const screens = collectScreens(children);
        const current = screens.find(
          (candidate) => candidate.name === active.name,
        );
        if (!current) {
          return null;
        }
        const renderScreen = current.children;
        return typeof renderScreen === 'function'
          ? renderScreen({ navigation, route: { params: active.params ?? {} } })
          : null;
      };
      return { Navigator, Screen };
    },
  };
});
import { AdminDashboardResponse, ApprovalRequest, CoordinationTrackingResponse, EscalationListResponse } from '../../src/api/contract';
import { SessionController } from '../../src/auth/sessionController';
import { CoordinationApi } from '../../src/coordination/coordinationApi';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { FestivalApi } from '../../src/festival/festivalApi';
import { RootNavigator } from '../../src/navigation/RootNavigator';
import { getRoleHomeConfig, HomeActionKey } from '../../src/roles/roleConfig';
import { HomeScreen } from '../../src/screens/HomeScreen';
import { RestoreErrorScreen } from '../../src/screens/RestoreErrorScreen';

const actionLabels: Record<HomeActionKey, string> = {
  myTasks: 'My tasks',
  openTasks: 'Open tasks',
  createdTasks: 'Created tasks',
  delegatedTasks: 'Delegated tasks',
  createTask: 'Create task',
  verticalOverview: 'Vertical overview',
  team: 'My team',
  approvals: 'Approvals',
  settings: 'Settings',
  notifications: 'Notifications',
  festivalOverview: 'Festival overview',
  festivalHeads: 'Heads directory',
  ahContacts: 'AH contacts',
  announcements: 'Announcements',
  festivalTasks: 'Festival tasks',
  assignedFestivalTasks: 'Tasks from FC',
  coordination: 'Coordination',
  escalations: 'Escalations',
  adminDashboard: 'Admin dashboard',
};

function homeActionLabel(role: string, action: HomeActionKey): string {
  if (action === 'myTasks' && role !== 'Volunteer') return 'Incoming tasks';
  if (action === 'team' && ['FC', 'FCO'].includes(role)) return 'Organization directory';
  return actionLabels[action];
}

describe('HomeScreen', () => {
  it('shows the role and verticals returned by GET /me and signs out', async () => {
    const onSignOut = jest.fn(async () => undefined);
    await render(
      <HomeScreen
        me={{
          id: 7,
          name: 'Test Person',
          role: 'HEAD',
          vertical_ids: [4, 5],
        }}
        onSignOut={onSignOut}
      />,
    );

    expect(screen.getByText('HEAD')).toBeTruthy();
    expect(screen.getByText('4, 5')).toBeTruthy();
    expect(screen.queryByText('tok_')).toBeNull();

    await fireEvent.press(screen.getByText('Sign out'));
    expect(onSignOut).toHaveBeenCalledTimes(1);
  });

  it('shows None when the person has no verticals', async () => {
    await render(
      <HomeScreen
        me={{ id: 7, name: 'Test Person', role: 'ADMIN', vertical_ids: [] }}
        onSignOut={jest.fn()}
      />,
    );

    expect(screen.getByText('None')).toBeTruthy();
  });

  it('renders all FCO actions and makes each reachable inside the scroll container', async () => {
    const handlers: Partial<Record<HomeActionKey, jest.Mock>> = {
      festivalOverview: jest.fn(),
      team: jest.fn(),
      myTasks: jest.fn(),
      createdTasks: jest.fn(),
      delegatedTasks: jest.fn(),
      coordination: jest.fn(),
      approvals: jest.fn(),
      escalations: jest.fn(),
      announcements: jest.fn(),
      notifications: jest.fn(),
      settings: jest.fn(),
    };
    await render(
      <HomeScreen
        me={{ id: 21, name: 'Coordinator One', role: 'FCO', vertical_ids: [] }}
        onSignOut={jest.fn()}
        onOpenFestivalOverview={handlers.festivalOverview}
        onOpenTeam={handlers.team}
        onOpenMyTasks={handlers.myTasks}
        onOpenCreatedTasks={handlers.createdTasks}
        onOpenDelegatedTasks={handlers.delegatedTasks}
        onOpenCoordination={handlers.coordination}
        onOpenApprovals={handlers.approvals}
        onOpenEscalations={handlers.escalations}
        onOpenAnnouncements={handlers.announcements}
        onOpenNotifications={handlers.notifications}
        onOpenSettings={handlers.settings}
      />,
    );

    const scroll = screen.getByTestId('home-scroll');
    expect(scroll.props.contentContainerStyle).toEqual(
      expect.objectContaining({ paddingBottom: expect.any(Number) }),
    );
    expect(scroll.props.contentContainerStyle.paddingBottom).toBeGreaterThan(0);

    const actions = getRoleHomeConfig('FCO').actions;
    expect(actions).toHaveLength(11);
    for (const action of actions) {
      const label = homeActionLabel('FCO', action);
      const button = within(scroll).getByText(label);
      await fireEvent.press(button);
      expect(handlers[action]).toHaveBeenCalledTimes(1);
    }
  });

  it('groups FCO actions into Needs your action, Coordinate and Overview with count badges and still scrolls', async () => {
    const handlers: Partial<Record<HomeActionKey, jest.Mock>> = {
      festivalOverview: jest.fn(),
      team: jest.fn(),
      myTasks: jest.fn(),
      createdTasks: jest.fn(),
      delegatedTasks: jest.fn(),
      coordination: jest.fn(),
      approvals: jest.fn(),
      escalations: jest.fn(),
      announcements: jest.fn(),
      notifications: jest.fn(),
      settings: jest.fn(),
    };
    await render(
      <HomeScreen
        me={{ id: 21, name: 'Coordinator One', role: 'FCO', vertical_ids: [] }}
        onSignOut={jest.fn()}
        approvalCount={1}
        escalationCount={2}
        unreadCount={3}
        onOpenFestivalOverview={handlers.festivalOverview}
        onOpenTeam={handlers.team}
        onOpenMyTasks={handlers.myTasks}
        onOpenCreatedTasks={handlers.createdTasks}
        onOpenDelegatedTasks={handlers.delegatedTasks}
        onOpenCoordination={handlers.coordination}
        onOpenApprovals={handlers.approvals}
        onOpenEscalations={handlers.escalations}
        onOpenAnnouncements={handlers.announcements}
        onOpenNotifications={handlers.notifications}
        onOpenSettings={handlers.settings}
      />,
    );

    const scroll = screen.getByTestId('home-scroll');
    expect(scroll.props.contentContainerStyle.paddingBottom).toBeGreaterThan(0);
    for (const title of ['Needs your action', 'Coordinate', 'Overview']) {
      expect(within(scroll).getByText(title)).toBeTruthy();
    }
    const needsAction = within(screen.getByTestId('home-group-needs_action'));
    expect(needsAction.getByText('Approvals (1)')).toBeTruthy();
    expect(needsAction.getByText('Escalations (2)')).toBeTruthy();
    const coordinate = within(screen.getByTestId('home-group-coordinate'));
    for (const label of [
      'Organization directory',
      'Incoming tasks',
      'Created tasks',
      'Delegated tasks',
      'Announcements',
      'Coordination',
    ]) {
      expect(coordinate.getByText(label)).toBeTruthy();
    }
    const overview = within(screen.getByTestId('home-group-overview'));
    for (const label of [
      'Festival overview',
      'Notifications (3)',
      'Settings',
    ]) {
      expect(overview.getByText(label)).toBeTruthy();
    }
    expect(within(scroll).getAllByRole('button')).toHaveLength(12);
    await fireEvent.press(needsAction.getByText('Approvals (1)'));
    expect(handlers.approvals).toHaveBeenCalledTimes(1);
    await fireEvent.press(needsAction.getByText('Escalations (2)'));
    expect(handlers.escalations).toHaveBeenCalledTimes(1);
  });

  it('only groups FCO home; other roles keep a flat action list and no escalation count', async () => {
    for (const role of ['FC', 'Head', 'AH', 'Volunteer', 'Admin']) {
      const { unmount } = await render(
        <HomeScreen
          me={{ id: 7, name: 'Test Person', role, vertical_ids: [] }}
          onSignOut={jest.fn()}
          escalationCount={2}
        />,
      );
      expect(screen.queryByTestId('home-group-needs_action')).toBeNull();
      expect(screen.queryByText('Needs your action')).toBeNull();
      expect(screen.queryByText('Coordinate')).toBeNull();
      expect(screen.queryByText('Overview')).toBeNull();
      expect(screen.queryByText('Escalations (2)')).toBeNull();
      expect(screen.queryByText('Escalations')).toBeNull();
      await unmount();
    }
    for (const role of ['FC', 'Volunteer']) {
      const { unmount } = await render(
        <HomeScreen
          me={{ id: 7, name: 'Test Person', role, vertical_ids: [] }}
          onSignOut={jest.fn()}
          approvalCount={1}
        />,
      );
      expect(screen.queryByText('Approvals (1)')).toBeNull();
      expect(screen.queryByText('Approvals')).toBeNull();
      await unmount();
    }
  });

  it('renders no role actions outside the scrollable container', async () => {
    const roles = ['Volunteer', 'AH', 'Head', 'Admin', 'FC', 'FCO', 'Unknown'];
    for (const role of roles) {
      const { unmount } = await render(
        <HomeScreen
          me={{ id: 7, name: 'Test Person', role, vertical_ids: [] }}
          onSignOut={jest.fn()}
        />,
      );
      const scroll = screen.getByTestId('home-scroll');
      const actions = getRoleHomeConfig(role).actions;
      expect(within(scroll).getAllByRole('button')).toHaveLength(actions.length + 1);
      expect(screen.getAllByRole('button')).toHaveLength(actions.length + 1);
      for (const action of actions) {
        expect(within(scroll).getByText(homeActionLabel(role, action))).toBeTruthy();
      }
      await unmount();
    }
  });

  it('renders Admin dashboard for Admin only and loads it from the server', async () => {
    const adminPayload: AdminDashboardResponse = {
      messages: { total: 30, last_24h: 4, unknown_sender_last_24h: 2 },
      buckets: { PENDING: 3 },
      relevance: { relevant: 8, irrelevant: 2, failed: 1, unclassified: 1 },
      proposals: { pending_review: 2, accepted: 9, rejected: 1 },
      tasks: { total: 8, by_status: { NOT_STARTED: 3 }, by_vertical: [] },
      notifications: {
        pending: 1,
        delivered: 46,
        retrying: 2,
        exhausted: 0,
        no_endpoint: 1,
      },
      backlog: { unprocessed_buckets: 3, oldest_age_seconds: 120 },
      otp: { failed_last_24h: 1 },
      system: { processing_paused: false, delivery_paused: true },
    };
    const dashboardApi = {
      verticals: jest.fn(async () => ({ verticals: [] })),
      admin: jest.fn(async () => adminPayload),
    } as unknown as DashboardApi;
    const controller = {
      getToken: jest.fn(async () => 'session-token'),
      signOut: jest.fn(),
    } as unknown as SessionController;

    const admin = await render(
      <RootNavigator
        controller={controller}
        state={{
          status: 'signedIn',
          me: { id: 1, name: 'Admin One', role: 'Admin', vertical_ids: [] },
        }}
        dashboardApi={dashboardApi}
      />,
    );
    await fireEvent.press(await screen.findByText('Admin dashboard'));
    await waitFor(() =>
      expect(screen.getByText('Messages total: 30')).toBeTruthy(),
    );
    expect(dashboardApi.admin).toHaveBeenCalledWith('session-token');
    await admin.unmount();

    await render(
      <RootNavigator
        controller={controller}
        state={{
          status: 'signedIn',
          me: { id: 7, name: 'Vol One', role: 'Volunteer', vertical_ids: [1] },
        }}
        dashboardApi={dashboardApi}
      />,
    );
    expect(screen.queryByText('Admin dashboard')).toBeNull();
  });

  it('navigates an FCO to Approvals and shows the pending-count badge', async () => {
    const pending: ApprovalRequest = {
      request_id: 5,
      task_id: 22,
      requester_person_id: 4,
      requester_name: 'AH One',
      request_message: 'Need help',
      responsible_vertical_id: 2,
      responsible_vertical_name: 'Logistics',
      source_vertical_id: 1,
      source_vertical_name: 'Decor',
      task_description: 'Move chairs',
      task_type: 'CROSS_VERTICAL',
      assignment_mode: 'OPEN',
      people_needed: 2,
      people_needed_unlimited: false,
      created_at: '2026-12-14T10:00:00+00:00',
      decision: null,
      decision_message: null,
    };
    const dashboardApi = {
      verticals: jest.fn(async () => ({ verticals: [] })),
      approvals: jest
        .fn()
        .mockResolvedValueOnce({ approvals: [pending] })
        .mockResolvedValue({ approvals: [] }),
    } as unknown as DashboardApi;
    const coordinationApi = {
      escalations: jest.fn(async (): Promise<EscalationListResponse> => ({ escalations: [] })),
      tracking: jest.fn(async (): Promise<CoordinationTrackingResponse> => ({
        pending_requests: [],
        decided_requests: [],
        outstanding_tasks: [],
      })),
    } as unknown as CoordinationApi;
    const controller = {
      getToken: jest.fn(async () => 'session-token'),
      signOut: jest.fn(),
    } as unknown as SessionController;

    await render(
      <RootNavigator
        controller={controller}
        state={{
          status: 'signedIn',
          me: { id: 21, name: 'Coordinator One', role: 'FCO', vertical_ids: [] },
        }}
        dashboardApi={dashboardApi}
        coordinationApi={coordinationApi}
      />,
    );

    const approvalsButton = await screen.findByText('Approvals (1)');
    await fireEvent.press(approvalsButton);
    await waitFor(() =>
      expect(screen.getByText('No pending approvals.')).toBeTruthy(),
    );
  });

  it('opens Compose and Sent from Announcements for FC/FCO only', async () => {
    const festivalApi = {
      announcementFeed: jest.fn(async () => ({ announcements: [] })),
      sentAnnouncements: jest.fn(async () => ({ announcements: [] })),
    } as unknown as FestivalApi;
    const dashboardApi = {
      verticals: jest.fn(async () => ({ verticals: [] })),
    } as unknown as DashboardApi;
    const controller = {
      getToken: jest.fn(async () => 'session-token'),
      signOut: jest.fn(),
    } as unknown as SessionController;

    const fc = await render(
      <RootNavigator
        controller={controller}
        state={{
          status: 'signedIn',
          me: { id: 20, name: 'Festival Chief', role: 'FC', vertical_ids: [] },
        }}
        dashboardApi={dashboardApi}
        festivalApi={festivalApi}
      />,
    );
    await fireEvent.press(await screen.findByText('Announcements'));
    await waitFor(() => expect(screen.getByText('No announcements yet.')).toBeTruthy());
    await fireEvent.press(screen.getByText('Compose announcement'));
    expect(screen.getByTestId('announcement-content')).toBeTruthy();
    await fc.unmount();

    const fco = await render(
      <RootNavigator
        controller={controller}
        state={{
          status: 'signedIn',
          me: { id: 21, name: 'Coordinator One', role: 'FCO', vertical_ids: [] },
        }}
        dashboardApi={dashboardApi}
        festivalApi={festivalApi}
      />,
    );
    await fireEvent.press(await screen.findByText('Announcements'));
    await waitFor(() => expect(screen.getByText('No announcements yet.')).toBeTruthy());
    await fireEvent.press(screen.getByText('Sent announcements'));
    await waitFor(() => expect(festivalApi.sentAnnouncements).toHaveBeenCalledWith('session-token'));
    await fco.unmount();

    const head = await render(
      <RootNavigator
        controller={controller}
        state={{
          status: 'signedIn',
          me: { id: 8, name: 'Head Two', role: 'Head', vertical_ids: [1] },
        }}
        dashboardApi={dashboardApi}
        festivalApi={festivalApi}
      />,
    );
    await fireEvent.press(await screen.findByText('Announcements'));
    await waitFor(() => expect(screen.getByText('No announcements yet.')).toBeTruthy());
    expect(screen.queryByText('Compose announcement')).toBeNull();
    expect(screen.queryByText('Sent announcements')).toBeNull();
    await head.unmount();
  });
});

describe('RestoreErrorScreen', () => {
  it('offers retry and local sign-out', async () => {
    const onRetry = jest.fn();
    const onSignOut = jest.fn();
    await render(<RestoreErrorScreen onRetry={onRetry} onSignOut={onSignOut} />);

    expect(
      screen.getByText(
        'Could not reach the server. Check your connection and try again.',
      ),
    ).toBeTruthy();

    await fireEvent.press(screen.getByText('Retry'));
    await fireEvent.press(screen.getByText('Sign out'));

    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(onSignOut).toHaveBeenCalledTimes(1);
  });
});
