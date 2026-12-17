import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import {
  CoordinationPendingRequest,
  CoordinationTrackingResponse,
  Escalation,
} from '../../src/api/contract';
import { CoordinationApi } from '../../src/coordination/coordinationApi';
import {
  CoordinationScreen,
  EscalationDetailScreen,
  EscalationInboxScreen,
  orderPendingRequests,
} from '../../src/screens/CoordinationScreens';

const pending: CoordinationPendingRequest = {
  request_id: 5,
  task_id: 22,
  requester_person_id: 4,
  requester_name: 'AH One',
  request_message: 'Need help',
  source_vertical_id: 1,
  source_vertical_name: 'Decor',
  responsible_vertical_id: 2,
  responsible_vertical_name: 'Logistics',
  task_description: 'Move chairs',
  created_at: '2026-12-14T10:00:00+00:00',
  elapsed_seconds: 5400,
  stale: false,
};

const escalation: Escalation = {
  id: 9,
  task_id: 22,
  approval_request_id: 5,
  title: 'Stage access blocked',
  description: 'Conflicting instructions',
  status: 'ESCALATED_TO_FCO',
  raised_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:00:00+00:00',
  raised_by: { person_id: 4, name: 'AH One', role: 'AH' },
  handler_person_id: null,
  task: {
    id: 22,
    description: 'Move chairs',
    task_type: 'CROSS_VERTICAL',
    approval_state: 'PENDING',
    cancellation: 'NONE',
    created_at: '2026-12-14T09:00:00+00:00',
    source_vertical_id: 1,
    source_vertical_name: 'Decor',
    responsible_vertical_id: 2,
    responsible_vertical_name: 'Logistics',
    request_message: 'Need help',
  },
  history: [
    {
      id: 1,
      action_type: 'COORDINATION_ACTION',
      old_status: null,
      new_status: null,
      details: 'Called the Head',
      actor_person_id: 20,
      actor_name: 'Coordinator One',
      actor_role: 'FCO',
      acted_at: '2026-12-14T10:30:00+00:00',
    },
  ],
  task_history: [],
};

const tracking: CoordinationTrackingResponse = {
  pending_requests: [pending],
  decided_requests: [
    {
      request_id: 6,
      task_id: 23,
      decision: 'APPROVED',
      decision_message: null,
      decider_person_id: 20,
      decider_name: 'Coordinator One',
      decider_role: 'FCO',
      decided_at: '2026-12-14T11:00:00+00:00',
    },
  ],
  outstanding_tasks: [
    {
      task_id: 22,
      description: 'Move chairs',
      source_vertical_id: 1,
      source_vertical_name: 'Decor',
      responsible_vertical_id: 2,
      responsible_vertical_name: 'Logistics',
      approval_state: 'APPROVED',
      assignment_mode: 'OPEN',
      people_needed: 2,
      people_needed_unlimited: false,
      accepted_count: 1,
      completed_count: 0,
      created_at: '2026-12-14T09:00:00+00:00',
      elapsed_seconds: 90000,
    },
  ],
};

const getToken = async () => 'token';

function baseApi(overrides: Partial<CoordinationApi> = {}): CoordinationApi {
  return {
    tracking: jest.fn(async () => tracking),
    nudge: jest.fn(async () => ({
      item_type: 'APPROVAL_REQUEST' as const,
      item_id: 5,
      nudged_person_ids: [2],
      skipped_person_ids: [],
      notified: 1,
    })),
    raiseEscalation: jest.fn(async () => ({ escalation, notified: 1 })),
    escalations: jest.fn(async () => ({ escalations: [escalation] })),
    escalation: jest.fn(async () => ({ escalation })),
    updateEscalationStatus: jest.fn(async () => ({
      escalation: { ...escalation, status: 'RECEIVED' as const },
    })),
    addEscalationAction: jest.fn(async () => ({ escalation })),
    ...overrides,
  };
}

describe('S5c coordination screens', () => {
  it('shows pending, decided and outstanding work with age but no volunteer detail', async () => {
    const api = baseApi();
    await render(<CoordinationScreen api={api} getToken={getToken} />);
    await waitFor(() =>
      expect(screen.getByText('Pending approvals')).toBeTruthy(),
    );
    expect(screen.getByText('Decided requests')).toBeTruthy();
    expect(screen.getByText('Outstanding work')).toBeTruthy();
    expect(screen.getAllByText('Move chairs')).toHaveLength(2);
    expect(screen.getByText('AH One · Decor → Logistics')).toBeTruthy();
    expect(screen.getByText('Waiting 1h 30m')).toBeTruthy();
    expect(screen.getByText('Request 6 · APPROVED')).toBeTruthy();
    expect(screen.getByText('Coordinator One (FCO)')).toBeTruthy();
    expect(screen.getByText('accepted 1 of 2, completed 0')).toBeTruthy();
    expect(screen.getByText('Open 1d 1h')).toBeTruthy();
    expect(screen.queryByText(/volunteer/i)).toBeNull();
  });

  it('marks only stale pending requests in the UI', async () => {
    const fresh: CoordinationPendingRequest = {
      ...pending,
      request_id: 7,
      task_description: 'Fresh request',
      elapsed_seconds: 60,
      stale: false,
    };
    const stale: CoordinationPendingRequest = {
      ...pending,
      elapsed_seconds: 12 * 60 * 60 + 1,
      stale: true,
    };
    const api = baseApi({
      tracking: jest.fn(async () => ({
        ...tracking,
        pending_requests: [fresh, stale],
      })),
    });
    await render(<CoordinationScreen api={api} getToken={getToken} />);
    await waitFor(() =>
      expect(screen.getByTestId('coordination-stale-5')).toBeTruthy(),
    );
    expect(screen.getByText('Stale')).toBeTruthy();
    expect(screen.queryByTestId('coordination-stale-7')).toBeNull();
  });

  it('orders stale pending requests first and then the longest waiting', () => {
    const freshLong: CoordinationPendingRequest = {
      ...pending,
      request_id: 7,
      elapsed_seconds: 600,
      stale: false,
    };
    const staleNew: CoordinationPendingRequest = {
      ...pending,
      request_id: 8,
      elapsed_seconds: 200,
      stale: true,
    };
    const staleOld: CoordinationPendingRequest = {
      ...pending,
      request_id: 5,
      elapsed_seconds: 900,
      stale: true,
    };
    expect(
      orderPendingRequests([freshLong, staleNew, staleOld]).map(
        (item) => item.request_id,
      ),
    ).toEqual([5, 8, 7]);
  });

  it('nudges one pending approval or one outstanding task explicitly', async () => {
    const api = baseApi();
    await render(<CoordinationScreen api={api} getToken={getToken} />);
    await waitFor(() =>
      expect(
        screen.getByTestId('coordination-nudge-APPROVAL_REQUEST-5'),
      ).toBeTruthy(),
    );
    await fireEvent.press(
      screen.getByTestId('coordination-nudge-APPROVAL_REQUEST-5'),
    );
    await waitFor(() =>
      expect(api.nudge).toHaveBeenCalledWith(
        'token',
        { item_type: 'APPROVAL_REQUEST', item_id: 5 },
        expect.any(String),
      ),
    );
    await fireEvent.press(screen.getByTestId('coordination-nudge-TASK-22'));
    await waitFor(() =>
      expect(api.nudge).toHaveBeenCalledWith(
        'token',
        { item_type: 'TASK', item_id: 22 },
        expect.any(String),
      ),
    );
    expect(screen.getByText('Nudged 1, skipped 0')).toBeTruthy();
  });

  it('shows the escalation inbox and opens one escalation', async () => {
    const onOpenEscalation = jest.fn();
    const api = baseApi();
    await render(
      <EscalationInboxScreen
        api={api}
        getToken={getToken}
        onOpenEscalation={onOpenEscalation}
      />,
    );
    await waitFor(() =>
      expect(screen.getByText('Raised by AH One (AH)')).toBeTruthy(),
    );
    expect(screen.getByText('Stage access blocked')).toBeTruthy();
    expect(screen.getByText('Conflicting instructions')).toBeTruthy();
    expect(screen.getByText('ESCALATED_TO_FCO')).toBeTruthy();
    expect(screen.getByText('Decor → Logistics')).toBeTruthy();
    expect(screen.getByTestId('escalation-card-9-age')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('escalation-row-9'));
    expect(onOpenEscalation).toHaveBeenCalledWith(9);
  });

  it('renders escalation cards in title, description, status, raiser, verticals, age order', async () => {
    const api = baseApi();
    await render(
      <EscalationInboxScreen
        api={api}
        getToken={getToken}
        onOpenEscalation={jest.fn()}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('escalation-card-9-title')).toBeTruthy(),
    );
    const card = screen.getByTestId('escalation-row-9');
    const ids = card.children
      .map((child) =>
        typeof child === 'string' ? undefined : child.props?.testID,
      )
      .filter(Boolean);
    expect(ids).toEqual([
      'escalation-card-9-title',
      'escalation-card-9-description',
      'escalation-card-9-status',
      'escalation-card-9-raiser',
      'escalation-card-9-verticals',
      'escalation-card-9-age',
    ]);
  });

  it('shows FCO detail, advances status and records a coordination action', async () => {
    const api = baseApi();
    await render(
      <EscalationDetailScreen
        api={api}
        escalationId={9}
        getToken={getToken}
        onBack={jest.fn()}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('escalation-detail-title')).toBeTruthy(),
    );
    expect(screen.getByText('Stage access blocked')).toBeTruthy();
    expect(screen.getByText('Conflicting instructions')).toBeTruthy();
    expect(screen.getByText('Status: ESCALATED_TO_FCO')).toBeTruthy();
    expect(screen.getByText('Raised by AH One (AH)')).toBeTruthy();
    expect(screen.getByTestId('escalation-detail-age')).toBeTruthy();
    expect(screen.getByText('Called the Head')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('escalation-advance'));
    await waitFor(() =>
      expect(api.updateEscalationStatus).toHaveBeenCalledWith(
        'token',
        9,
        { status: 'RECEIVED' },
        expect.any(String),
      ),
    );
    await fireEvent.changeText(
      screen.getByTestId('escalation-action-details'),
      'Called the Head',
    );
    await fireEvent.press(screen.getByTestId('escalation-action-save'));
    await waitFor(() =>
      expect(api.addEscalationAction).toHaveBeenCalledWith(
        'token',
        9,
        { details: 'Called the Head' },
        expect.any(String),
      ),
    );
    expect(screen.queryByText(/reassign/i)).toBeNull();
  });

  it('shows a raiser status-only escalation without FCO controls', async () => {
    const raiser: Escalation = {
      id: 9,
      title: 'Stage access blocked',
      description: null,
      status: 'UNDER_REVIEW',
      raised_at: '2026-12-14T10:00:00+00:00',
      updated_at: '2026-12-14T11:00:00+00:00',
    };
    const api = baseApi({
      escalation: jest.fn(async () => ({ escalation: raiser })),
    });
    await render(
      <EscalationDetailScreen
        api={api}
        escalationId={9}
        getToken={getToken}
        onBack={jest.fn()}
      />,
    );
    await waitFor(() =>
      expect(screen.getByText('Status: UNDER_REVIEW')).toBeTruthy(),
    );
    expect(screen.queryByTestId('escalation-advance')).toBeNull();
    expect(screen.queryByTestId('escalation-action-save')).toBeNull();
  });

  it('offers no further transition once an escalation is resolved', async () => {
    const resolved: Escalation = {
      ...escalation,
      status: 'RESOLVED',
    };
    const api = baseApi({
      escalation: jest.fn(async () => ({ escalation: resolved })),
    });
    await render(
      <EscalationDetailScreen
        api={api}
        escalationId={9}
        getToken={getToken}
        onBack={jest.fn()}
      />,
    );
    await waitFor(() =>
      expect(screen.getByText('Status: RESOLVED')).toBeTruthy(),
    );
    expect(screen.queryByTestId('escalation-advance')).toBeNull();
  });
});
