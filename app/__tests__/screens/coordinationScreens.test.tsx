import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import {
  CoordinationPendingRequest,
  CoordinationTaskDetail,
  CoordinationTrackingResponse,
  Escalation,
} from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { CoordinationApi } from '../../src/coordination/coordinationApi';
import {
  CoordinationScreen,
  CoordinationTaskDetailScreen,
  ESCALATION_STEPS,
  EscalationDetailScreen,
  EscalationInboxScreen,
  orderPendingRequests,
  orderTrackingEntries,
} from '../../src/screens/CoordinationScreens';
import { STATUS_TONES } from '../../src/theme/status';
import { colors } from '../../src/theme/tokens';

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

const taskDetailSample: CoordinationTaskDetail = {
  task_id: 22,
  description: 'Deliver barriers',
  source_vertical_id: 1,
  source_vertical_name: 'Logistics',
  responsible_vertical_id: 2,
  responsible_vertical_name: 'Security',
  creator: { person_id: 2, name: 'Head One', role: 'Head' },
  approval_state: 'NOT_REQUIRED',
  cancellation: 'ACTIVE',
  assignment_mode: 'OPEN',
  people_needed: 3,
  people_needed_unlimited: false,
  created_at: '2026-12-14T10:00:00+00:00',
  approval_request: null,
  work_status_counts: {
    accepted: 2,
    not_started: 1,
    in_progress: 1,
    completed: 0,
  },
  state_history: [
    {
      id: 1,
      field_name: 'work_status',
      old_value: 'NOT_STARTED',
      new_value: 'IN_PROGRESS',
      reason: null,
      changed_at: '2026-12-14T11:00:00+00:00',
    },
  ],
  escalation: {
    id: 9,
    title: 'Need barrier handover alignment',
    status: 'ESCALATED_TO_FCO',
    raised_at: '2026-12-14T10:30:00+00:00',
  },
};

function baseApi(overrides: Partial<CoordinationApi> = {}): CoordinationApi {
  return {
    tracking: jest.fn(async () => tracking),
    taskDetail: jest.fn(async () => ({ task: taskDetailSample })),
    overrideApproval: jest.fn(async () => ({
      request_id: 6,
      task_id: 23,
      decision: 'APPROVED' as const,
      message: 'FCO override',
      decided_by: 21,
      decided_at: '2026-12-14T12:00:00+00:00',
      approval_state: 'APPROVED' as const,
      changed: true,
      notified: 1,
    })),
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
  it('shows one unified list with status chips, legend and age but no volunteer detail', async () => {
    const api = baseApi();
    await render(<CoordinationScreen api={api} getToken={getToken} />);
    await waitFor(() =>
      expect(screen.getByTestId('coordination-legend')).toBeTruthy(),
    );
    expect(screen.getByTestId('coordination-legend').props.children).toMatch(
      /Stale/,
    );
    expect(screen.queryByText('Pending approvals')).toBeNull();
    expect(screen.queryByText('Decided requests')).toBeNull();
    expect(screen.queryByText('Outstanding work')).toBeNull();
    expect(screen.getAllByText('Move chairs')).toHaveLength(2);
    expect(screen.getByText('AH One · Decor → Logistics')).toBeTruthy();
    expect(screen.getByText('Waiting 1h 30m')).toBeTruthy();
    expect(screen.getByText('Request 6')).toBeTruthy();
    expect(screen.getByTestId('coordination-status-pending-5')).toBeTruthy();
    expect(screen.getByTestId('coordination-status-outstanding-22')).toBeTruthy();
    expect(screen.getByTestId('coordination-status-decided-6')).toBeTruthy();
    expect(screen.getByText('Coordinator One (FCO)')).toBeTruthy();
    expect(screen.getByText('accepted 1 of 2, completed 0')).toBeTruthy();
    expect(screen.getByText('Open 1d 1h')).toBeTruthy();
    expect(screen.queryByText(/volunteer/i)).toBeNull();
  });

  it('renders stale pending requests first across the unified list and uses token status colours', async () => {
    const fresh: CoordinationPendingRequest = {
      ...pending,
      request_id: 7,
      task_description: 'Fresh request',
      elapsed_seconds: 60,
      stale: false,
    };
    const stale: CoordinationPendingRequest = {
      ...pending,
      request_id: 5,
      task_description: 'Stale request',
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
      expect(screen.getByTestId('coordination-entry-pending-5')).toBeTruthy(),
    );
    const entries = screen.getAllByTestId(/^coordination-entry-/);
    expect(entries.map((entry) => entry.props.testID)).toEqual([
      'coordination-entry-pending-5',
      'coordination-entry-pending-7',
      'coordination-entry-outstanding-22',
      'coordination-entry-decided-6',
    ]);
    const staleChip = screen.getByTestId('coordination-status-pending-5');
    expect(staleChip.props.children).toBe('Stale');
    expect(staleChip.props.style).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          color: STATUS_TONES.stale.color,
          backgroundColor: STATUS_TONES.stale.backgroundColor,
        }),
      ]),
    );
    expect(STATUS_TONES.stale.color).toBe(colors.destructive);
    expect(STATUS_TONES.pending.color).toBe(colors.warning);
    expect(STATUS_TONES.approved.color).toBe(colors.success);
    expect(STATUS_TONES.denied.color).toBe(colors.destructive);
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
    expect(screen.getByTestId('coordination-status-pending-5').props.children).toBe(
      'Stale',
    );
    expect(screen.getByTestId('coordination-status-pending-7').props.children).toBe(
      'Pending',
    );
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
    expect(
      orderTrackingEntries({
        pending_requests: [freshLong, staleNew, staleOld],
        decided_requests: tracking.decided_requests,
        outstanding_tasks: tracking.outstanding_tasks,
      }).map((entry) =>
        entry.kind === 'pending'
          ? `pending-${entry.item.request_id}`
          : entry.kind === 'decided'
            ? `decided-${entry.item.request_id}`
            : `outstanding-${entry.item.task_id}`,
      ),
    ).toEqual([
      'pending-5',
      'pending-8',
      'pending-7',
      'outstanding-22',
      'decided-6',
    ]);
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
    expect(screen.getByTestId('escalation-card-9-status').props.children).toBe(
      'Escalated to FCO',
    );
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
    const ids = screen
      .getAllByTestId(/^escalation-card-9-/)
      .map((node) => node.props.testID);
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
    expect(screen.getByTestId('escalation-detail-status').props.children).toBe(
      'Escalated to FCO',
    );
    expect(screen.getByText('Raised by AH One (AH)')).toBeTruthy();
    expect(screen.getByTestId('escalation-detail-age')).toBeTruthy();
    expect(screen.getByText('Called the Head')).toBeTruthy();
    expect(screen.getByTestId('escalation-advance').props.accessibilityLabel).toBe(
      'Mark received',
    );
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

  it('shows the five-step indicator with completed ticks, highlighted current step and one-line meanings', async () => {
    const api = baseApi({
      escalation: jest.fn(async () => ({
        escalation: { ...escalation, status: 'UNDER_REVIEW' as const },
      })),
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
      expect(screen.getByTestId('escalation-step-UNDER_REVIEW')).toBeTruthy(),
    );
    expect(ESCALATION_STEPS).toHaveLength(5);
    for (const step of ESCALATION_STEPS) {
      expect(
        screen.getByTestId(`escalation-step-${step.status}-meaning`).props
          .children,
      ).toBe(step.meaning);
    }
    expect(
      screen.getByTestId('escalation-step-ESCALATED_TO_FCO-label').props
        .children,
    ).toEqual(['✓ ', 'Escalated to FCO']);
    expect(
      screen.getByTestId('escalation-step-RECEIVED-label').props.children,
    ).toEqual(['✓ ', 'Received']);
    expect(
      screen.getByTestId('escalation-step-UNDER_REVIEW-label').props.children,
    ).toEqual(['', 'Under Review']);
    expect(
      screen.getByTestId('escalation-step-UNDER_REVIEW').props
        .accessibilityState,
    ).toEqual({ selected: true });
    expect(
      screen.getByTestId('escalation-step-ESCALATED_TO_FCO').props
        .accessibilityState,
    ).toEqual({ selected: false });
    expect(
      screen.getByTestId('escalation-step-RESOLVED').props.accessibilityState,
    ).toEqual({ selected: false });
  });

  it('renders one primary outcome action and keeps the record-action button secondary', async () => {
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
      expect(screen.getByTestId('escalation-advance')).toBeTruthy(),
    );
    const advance = screen.getByTestId('escalation-advance');
    const secondary = screen.getByTestId('escalation-action-save');
    const advanceStyle = Array.isArray(advance.props.style)
      ? Object.assign({}, ...advance.props.style.filter(Boolean))
      : advance.props.style;
    const secondaryStyle = Array.isArray(secondary.props.style)
      ? Object.assign({}, ...secondary.props.style.filter(Boolean))
      : secondary.props.style;
    expect(advanceStyle.backgroundColor).toBe(colors.primary);
    expect(secondaryStyle.backgroundColor).toBe(colors.secondary);
    const labels = screen
      .getAllByRole('button')
      .map((button) => button.props.accessibilityLabel)
      .filter(Boolean);
    expect(labels.filter((label) => label === 'Mark received')).toHaveLength(1);
  });

  it('shows a compact action timeline', async () => {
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
      expect(screen.getByTestId('escalation-timeline')).toBeTruthy(),
    );
    expect(screen.getByTestId('escalation-timeline-item-1')).toBeTruthy();
    expect(screen.getByText('Called the Head')).toBeTruthy();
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
      expect(screen.getByTestId('escalation-detail-status').props.children).toBe(
        'Under Review',
      ),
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
      expect(screen.getByTestId('escalation-detail-status').props.children).toBe(
        'Resolved',
      ),
    );
    expect(screen.queryByTestId('escalation-advance')).toBeNull();
  });

  it('renders read-only cross-vertical task detail and links to escalation', async () => {
    const api = baseApi();
    const onOpenEscalation = jest.fn();
    await render(
      <CoordinationTaskDetailScreen
        api={api}
        taskId={22}
        getToken={getToken}
        onBack={jest.fn()}
        onOpenEscalation={onOpenEscalation}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('coordination-task-description')).toBeTruthy(),
    );
    expect(screen.getByTestId('coordination-task-creator').props.children).toEqual([
      'Created by ',
      'Head One',
      ' (',
      'Head',
      ')',
    ]);
    expect(screen.getByTestId('coordination-task-approval').props.children).toBe(
      'Approval not required',
    );
    expect(screen.getByTestId('coordination-task-counts')).toBeTruthy();
    await fireEvent.press(
      screen.getByTestId('coordination-task-open-escalation'),
    );
    expect(onOpenEscalation).toHaveBeenCalledWith(9);
  });

  it('confirms before overriding a denied request in tracking and links to task detail', async () => {
    const api = baseApi({
      tracking: jest.fn(async () => ({
        ...tracking,
        decided_requests: [
          {
            ...tracking.decided_requests[0],
            decision: 'DENIED',
          },
        ],
      })),
    });
    const onOpenTaskDetail = jest.fn();
    await render(
      <CoordinationScreen
        api={api}
        getToken={getToken}
        onOpenTaskDetail={onOpenTaskDetail}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('coordination-override-start-6')).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('coordination-view-task-pending-5'));
    expect(onOpenTaskDetail).toHaveBeenCalledWith(22);

    await fireEvent.press(screen.getByTestId('coordination-override-start-6'));
    expect(api.overrideApproval).not.toHaveBeenCalled();
    await fireEvent.changeText(
      screen.getByTestId('coordination-override-note-6'),
      'Approved after alignment',
    );
    await fireEvent.press(screen.getByTestId('coordination-override-confirm-6'));
    await waitFor(() =>
      expect(api.overrideApproval).toHaveBeenCalledWith(
        'token',
        6,
        { decision: 'APPROVED', message: 'Approved after alignment' },
        expect.any(String),
      ),
    );
  });

  it('requires a resolution note when resolving an escalation without prior notes and supports heads contact/nudge/override', async () => {
    const deniedCoordination: Escalation = {
      ...escalation,
      status: 'COORDINATION_IN_PROGRESS',
      approval_request_id: 6,
      task: { ...escalation.task!, approval_state: 'DENIED' },
      history: [],
    };
    const api = baseApi({
      escalation: jest.fn(async () => ({ escalation: deniedCoordination })),
    });
    const onOpenHeadsContacts = jest.fn();
    const onOpenTaskDetail = jest.fn();
    await render(
      <EscalationDetailScreen
        api={api}
        escalationId={9}
        getToken={getToken}
        onBack={jest.fn()}
        onOpenTaskDetail={onOpenTaskDetail}
        onOpenHeadsContacts={onOpenHeadsContacts}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('escalation-advance')).toBeTruthy(),
    );
    expect(screen.getByTestId('escalation-advance').props.accessibilityState?.disabled).toBe(true);

    await fireEvent.press(screen.getByTestId('escalation-heads-contacts'));
    expect(onOpenHeadsContacts).toHaveBeenCalledWith([1, 2]);
    await fireEvent.press(screen.getByTestId('escalation-view-task'));
    expect(onOpenTaskDetail).toHaveBeenCalledWith(22);

    await fireEvent.press(screen.getByTestId('escalation-override-start'));
    await fireEvent.press(screen.getByTestId('escalation-override-confirm'));
    await waitFor(() => expect(api.overrideApproval).toHaveBeenCalledTimes(1));

    await fireEvent.changeText(
      screen.getByTestId('escalation-resolve-note'),
      'Both verticals confirmed schedule',
    );
    await fireEvent.press(screen.getByTestId('escalation-advance'));
    await waitFor(() =>
      expect(api.updateEscalationStatus).toHaveBeenCalledWith(
        'token',
        9,
        { status: 'RESOLVED', note: 'Both verticals confirmed schedule' },
        expect.any(String),
      ),
    );
  });

  it('sends one nudge on double tap and reuses the idempotency key on retry', async () => {
    let attempt = 0;
    let resolveSecond!: (value: Awaited<ReturnType<CoordinationApi['nudge']>>) => void;
    const keys: string[] = [];
    const api = baseApi({
      nudge: jest.fn((_token, _body, key: string) => {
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
      expect(screen.getByText('Could not send the nudge.')).toBeTruthy(),
    );
    await fireEvent.press(
      screen.getByTestId('coordination-nudge-APPROVAL_REQUEST-5'),
    );
    await fireEvent.press(
      screen.getByTestId('coordination-nudge-APPROVAL_REQUEST-5'),
    );
    expect(api.nudge).toHaveBeenCalledTimes(2);
    expect(keys[1]).toBe(keys[0]);
    await act(async () => {
      resolveSecond({
        item_type: 'APPROVAL_REQUEST',
        item_id: 5,
        nudged_person_ids: [2],
        skipped_person_ids: [],
        notified: 1,
      });
    });
    await waitFor(() =>
      expect(screen.getByText('Nudged 1, skipped 0')).toBeTruthy(),
    );
  });

  it('advances an escalation once on double tap and reuses the idempotency key on retry', async () => {
    let attempt = 0;
    let resolveSecond!: (value: { escalation: Escalation }) => void;
    const keys: string[] = [];
    const api = baseApi({
      updateEscalationStatus: jest.fn((_token, _id, _body, key: string) => {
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
      <EscalationDetailScreen
        api={api}
        escalationId={9}
        getToken={getToken}
        onBack={jest.fn()}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('escalation-advance')).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('escalation-advance'));
    await waitFor(() =>
      expect(screen.getByText('Could not update the escalation.')).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('escalation-advance'));
    await fireEvent.press(screen.getByTestId('escalation-advance'));
    expect(api.updateEscalationStatus).toHaveBeenCalledTimes(2);
    expect(keys[1]).toBe(keys[0]);
    await act(async () => {
      resolveSecond({
        escalation: { ...escalation, status: 'RECEIVED' },
      });
    });
    await waitFor(() => expect(api.escalation).toHaveBeenCalledTimes(2));
  });
});
