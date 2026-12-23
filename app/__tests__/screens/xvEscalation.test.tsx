import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import {
  AhDashboardResponse,
  ApprovalRequest,
  DashboardHeadResponse,
  Escalation,
  EscalationRaiseResponse,
  EscalationSummary,
  Person,
  TaskItem,
  TaskProgress,
} from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { CoordinationApi } from '../../src/coordination/coordinationApi';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { AhCreatedTaskDetailScreen } from '../../src/screens/AhCreatedTaskDetailScreen';
import { ApprovalDetailScreen } from '../../src/screens/ApprovalDetailScreen';
import { TaskDetailScreen } from '../../src/screens/TaskDetailScreen';
import { TasksApi } from '../../src/tasks/tasksApi';

const HEAD: Person = { id: 2, name: 'Head One', role: 'Head', vertical_ids: [2] };
const AH: Person = { id: 4, name: 'AH One', role: 'AH', vertical_ids: [1] };
const FCO: Person = { id: 21, name: 'FCO One', role: 'FCO', vertical_ids: [] };
const VOLUNTEER: Person = {
  id: 7,
  name: 'Volunteer One',
  role: 'Volunteer',
  vertical_ids: [2],
};

function summary(
  overrides: Partial<EscalationSummary> = {},
): EscalationSummary {
  return {
    id: 9,
    title: 'Need clarification',
    description: null,
    status: 'ESCALATED_TO_FCO',
    raised_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:00:00+00:00',
    ...overrides,
  };
}

function escalationResponse(
  title: string,
  description: string | null = null,
): EscalationRaiseResponse {
  const escalation: Escalation = {
    id: 9,
    task_id: 22,
    approval_request_id: 31,
    title,
    description,
    status: 'ESCALATED_TO_FCO',
    raised_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:00:00+00:00',
  };
  return { escalation, notified: 1 };
}

function approval(overrides: Partial<ApprovalRequest> = {}): ApprovalRequest {
  return {
    request_id: 31,
    task_id: 22,
    requester_person_id: 4,
    requester_name: 'AH One',
    request_message: 'Please approve this request',
    responsible_vertical_id: 2,
    responsible_vertical_name: 'Decor',
    source_vertical_id: 1,
    source_vertical_name: 'Logistics',
    task_description: 'Prepare the stage',
    task_type: 'CROSS_VERTICAL',
    assignment_mode: 'OPEN',
    people_needed: 2,
    people_needed_unlimited: false,
    created_at: '2026-12-10T10:00:00+00:00',
    decision: null,
    decision_message: null,
    ...overrides,
  };
}

function task(overrides: Partial<TaskItem> = {}): TaskItem {
  return {
    id: 22,
    proposal_id: null,
    origin: 'MANUAL',
    task_type: 'CROSS_VERTICAL',
    source_vertical_id: 1,
    responsible_vertical_id: 2,
    creator_id: 4,
    creator_role: 'AH',
    description: 'Prepare the stage',
    assignment_mode: 'OPEN',
    people_needed: 2,
    people_needed_unlimited: false,
    cancellation: 'ACTIVE',
    version: 1,
    accepted_count: 0,
    completed_count: 0,
    my_assignment: null,
    ...overrides,
  };
}

function crossVerticalProgress(overrides: Partial<TaskItem> = {}): TaskProgress {
  return {
    task: task(overrides),
    assignees: [
      {
        person: VOLUNTEER,
        agreement: 'ACCEPTED',
        work_status: 'NOT_STARTED',
        cancelled: false,
      },
    ],
  };
}

function makeDashboard(overrides: Partial<DashboardApi> = {}): DashboardApi {
  return {
    approval: jest.fn(async () => ({ approval: approval() })),
    ah: jest.fn(),
    head: jest.fn(),
    volunteer: jest.fn(),
    verticals: jest.fn(),
    ahs: jest.fn(),
    approvals: jest.fn(),
    decideApproval: jest.fn(),
    manager: jest.fn(),
    ...overrides,
  } as unknown as DashboardApi;
}

function makeCoordinationApi(
  raiseEscalation: CoordinationApi['raiseEscalation'],
): CoordinationApi {
  const unused = jest.fn();
  return {
    tracking: unused as unknown as CoordinationApi['tracking'],
    nudge: unused as unknown as CoordinationApi['nudge'],
    raiseEscalation,
    escalations: unused as unknown as CoordinationApi['escalations'],
    escalation: unused as unknown as CoordinationApi['escalation'],
    updateEscalationStatus:
      unused as unknown as CoordinationApi['updateEscalationStatus'],
    addEscalationAction:
      unused as unknown as CoordinationApi['addEscalationAction'],
  } as unknown as CoordinationApi;
}

function makeTasksApi(overrides: Partial<TasksApi> = {}): TasksApi {
  const unused = jest.fn();
  return {
    list: unused,
    get: jest.fn(async () => ({ task: task() })),
    claim: unused,
    setAgreement: unused,
    updateStatus: unused,
    create: unused,
    cancel: unused,
    decline: unused,
    edit: unused,
    reassign: unused,
    ...overrides,
  } as unknown as TasksApi;
}

describe('ApprovalDetailScreen escalation to FCO', () => {
  it('lets an involved Head escalate a pending cross-vertical request with a title and description', async () => {
    let escalated = false;
    const approvalMock = jest.fn(async () => ({
      approval: approval(
        escalated ? { escalation: summary() } : {},
      ),
    }));
    const raiseEscalation = jest.fn(async () => {
      escalated = true;
      return escalationResponse('Need clarification', 'Please review');
    });
    const api = makeDashboard({ approval: approvalMock });
    const coordinationApi = makeCoordinationApi(raiseEscalation);

    await render(
      <ApprovalDetailScreen
        requestId={31}
        api={api}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={coordinationApi}
      />,
    );

    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(
      screen.getByTestId('escalate-title'),
      '  Need clarification  ',
    );
    await fireEvent.changeText(
      screen.getByTestId('escalate-description'),
      '  Please review  ',
    );
    expect(screen.getByTestId('escalate-title-counter').props.children).toEqual([
      18,
      '/',
      120,
    ]);
    expect(
      screen.getByTestId('escalate-description-counter').props.children,
    ).toEqual([13, '/', 1000]);
    await fireEvent.press(screen.getByTestId('escalate-submit'));

    await waitFor(() =>
      expect(raiseEscalation).toHaveBeenCalledWith(
        'token',
        {
          item_type: 'APPROVAL_REQUEST',
          item_id: 31,
          title: 'Need clarification',
          description: 'Please review',
        },
        expect.any(String),
      ),
    );
    await waitFor(() =>
      expect(screen.getByText('Escalated to FCO: ESCALATED_TO_FCO')).toBeTruthy(),
    );
    expect(screen.queryByTestId('escalate-open')).toBeNull();
    expect(approvalMock).toHaveBeenCalledTimes(2);
  });

  it('requires a title but allows an AH to escalate without a description', async () => {
    const raiseEscalation = jest.fn(async () => escalationResponse('Stage blocked'));
    const api = makeDashboard();
    await render(
      <ApprovalDetailScreen
        requestId={31}
        api={api}
        getToken={async () => 'token'}
        me={AH}
        coordinationApi={makeCoordinationApi(raiseEscalation)}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('escalate-open')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(
      screen.getByTestId('escalate-title'),
      'Stage blocked',
    );
    await fireEvent.press(screen.getByTestId('escalate-submit'));

    await waitFor(() =>
      expect(raiseEscalation).toHaveBeenCalledWith(
        'token',
        { item_type: 'APPROVAL_REQUEST', item_id: 31, title: 'Stage blocked' },
        expect.any(String),
      ),
    );
  });

  it('blocks a blank title before sending and shows inline validation', async () => {
    const raiseEscalation = jest.fn();
    const api = makeDashboard();
    await render(
      <ApprovalDetailScreen
        requestId={31}
        api={api}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={makeCoordinationApi(raiseEscalation)}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('escalate-open')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(screen.getByTestId('escalate-title'), '   ');
    await fireEvent.press(screen.getByTestId('escalate-submit'));

    expect(screen.getByText('Enter an escalation title.')).toBeTruthy();
    expect(raiseEscalation).not.toHaveBeenCalled();
  });

  it('blocks titles longer than 120 and descriptions longer than 1000 characters before sending', async () => {
    const raiseEscalation = jest.fn();
    const api = makeDashboard();
    await render(
      <ApprovalDetailScreen
        requestId={31}
        api={api}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={makeCoordinationApi(raiseEscalation)}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('escalate-open')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(
      screen.getByTestId('escalate-title'),
      'x'.repeat(121),
    );
    await fireEvent.press(screen.getByTestId('escalate-submit'));
    expect(screen.getByText(/120 characters or fewer/)).toBeTruthy();
    expect(raiseEscalation).not.toHaveBeenCalled();

    await fireEvent.changeText(screen.getByTestId('escalate-title'), 'Valid title');
    await fireEvent.changeText(
      screen.getByTestId('escalate-description'),
      'y'.repeat(1001),
    );
    await fireEvent.press(screen.getByTestId('escalate-submit'));
    expect(screen.getByText(/1000 characters or fewer/)).toBeTruthy();
    expect(raiseEscalation).not.toHaveBeenCalled();
  });

  it('hides the control when not cross-vertical, already decided, already escalated, or not Head/AH', async () => {
    const coordinationApi = makeCoordinationApi(jest.fn());
    const notCross = makeDashboard({
      approval: jest.fn(async () => ({
        approval: approval({ task_type: 'INTERNAL' }),
      })),
    });
    const { unmount } = await render(
      <ApprovalDetailScreen
        requestId={31}
        api={notCross}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={coordinationApi}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(screen.queryByTestId('escalate-open')).toBeNull();
    await unmount();

    const sameVertical = makeDashboard({
      approval: jest.fn(async () => ({
        approval: approval({ source_vertical_id: 2 }),
      })),
    });
    const second = await render(
      <ApprovalDetailScreen
        requestId={31}
        api={sameVertical}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={coordinationApi}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(screen.queryByTestId('escalate-open')).toBeNull();
    await second.unmount();

    const decided = makeDashboard({
      approval: jest.fn(async () => ({
        approval: approval({ decision: 'APPROVED', decision_message: 'Ok' }),
      })),
    });
    const third = await render(
      <ApprovalDetailScreen
        requestId={31}
        api={decided}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={coordinationApi}
      />,
    );
    await waitFor(() => expect(screen.getByText('Ok')).toBeTruthy());
    expect(screen.queryByTestId('escalate-open')).toBeNull();
    await third.unmount();

    const escalated = makeDashboard({
      approval: jest.fn(async () => ({
        approval: approval({ escalation: summary() }),
      })),
    });
    const fourth = await render(
      <ApprovalDetailScreen
        requestId={31}
        api={escalated}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={coordinationApi}
      />,
    );
    await waitFor(() =>
      expect(screen.getByText('Escalated to FCO: ESCALATED_TO_FCO')).toBeTruthy(),
    );
    expect(screen.queryByTestId('escalate-open')).toBeNull();
    await fourth.unmount();

    for (const person of [FCO, VOLUNTEER]) {
      const api = makeDashboard();
      const view = await render(
        <ApprovalDetailScreen
          requestId={31}
          api={api}
          getToken={async () => 'token'}
          me={person}
          coordinationApi={coordinationApi}
        />,
      );
      await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
      expect(screen.queryByTestId('escalate-open')).toBeNull();
      await view.unmount();
    }
  });

  it('reuses the idempotency key on a network retry and shows errors', async () => {
    let escalated = false;
    const raiseEscalation = jest
      .fn()
      .mockRejectedValueOnce(new ApiError('network'))
      .mockImplementationOnce(async () => {
        escalated = true;
        return escalationResponse('Try again');
      });
    const api = makeDashboard({
      approval: jest.fn(async () => ({
        approval: approval(escalated ? { escalation: summary() } : {}),
      })),
    });
    await render(
      <ApprovalDetailScreen
        requestId={31}
        api={api}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={makeCoordinationApi(raiseEscalation)}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('escalate-open')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(
      screen.getByTestId('escalate-title'),
      'Try again',
    );
    await fireEvent.press(screen.getByTestId('escalate-submit'));
    await waitFor(() =>
      expect(screen.getByText(/Could not reach the server/)).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('escalate-submit'));

    await waitFor(() => expect(raiseEscalation).toHaveBeenCalledTimes(2));
    expect(raiseEscalation.mock.calls[0][2]).toBe(raiseEscalation.mock.calls[1][2]);
    await waitFor(() =>
      expect(screen.getByText('Escalated to FCO: ESCALATED_TO_FCO')).toBeTruthy(),
    );
  });

  it('reloads and shows a conflict message when escalation conflicts with server state', async () => {
    let reloaded = false;
    const approvalMock = jest.fn(async () => {
      if (reloaded) {
        return {
          approval: approval({
            decision: 'APPROVED',
            decision_message: 'Already approved',
          }),
        };
      }
      return { approval: approval() };
    });
    const raiseEscalation = jest.fn(async () => {
      reloaded = true;
      throw new ApiError('conflict', 409, 'CONFLICT');
    });
    const api = makeDashboard({ approval: approvalMock });
    await render(
      <ApprovalDetailScreen
        requestId={31}
        api={api}
        getToken={async () => 'token'}
        me={HEAD}
        coordinationApi={makeCoordinationApi(raiseEscalation)}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('escalate-open')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(
      screen.getByTestId('escalate-title'),
      'Already approved',
    );
    await fireEvent.press(screen.getByTestId('escalate-submit'));

    await waitFor(() =>
      expect(screen.getByText(/changed on the server/)).toBeTruthy(),
    );
    expect(screen.getByText('Already approved')).toBeTruthy();
    expect(approvalMock).toHaveBeenCalledTimes(2);
  });

  it('sends one FCO nudge on double tap and reuses the idempotency key on retry', async () => {
    let attempt = 0;
    let resolveSecond!: (value: Awaited<ReturnType<CoordinationApi['nudge']>>) => void;
    const keys: string[] = [];
    const nudge = jest.fn((_token, _body, key: string) => {
      keys.push(key);
      attempt += 1;
      if (attempt === 1) {
        return Promise.reject(new ApiError('network'));
      }
      return new Promise((resolve) => {
        resolveSecond = resolve;
      });
    });
    const coordinationApi = {
      ...makeCoordinationApi(jest.fn()),
      nudge,
    } as unknown as CoordinationApi;
    await render(
      <ApprovalDetailScreen
        requestId={31}
        api={makeDashboard()}
        getToken={async () => 'token'}
        me={FCO}
        coordinationApi={coordinationApi}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('approval-nudge')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('approval-nudge'));
    await waitFor(() =>
      expect(screen.getByText('Could not send the nudge.')).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('approval-nudge'));
    await fireEvent.press(screen.getByTestId('approval-nudge'));
    expect(nudge).toHaveBeenCalledTimes(2);
    expect(keys[1]).toBe(keys[0]);
    await act(async () => {
      resolveSecond({
        item_type: 'APPROVAL_REQUEST',
        item_id: 31,
        nudged_person_ids: [2],
        skipped_person_ids: [],
        notified: 1,
      });
    });
    await waitFor(() =>
      expect(screen.getByText('Nudged 1, skipped 0')).toBeTruthy(),
    );
  });
});

describe('Task detail screens escalation to FCO', () => {
  it('lets an AH escalate a live cross-vertical task and then shows status', async () => {
    let escalated = false;
    const get = jest.fn(async () => ({
      task: task(escalated ? { escalation: summary() } : {}),
    }));
    const raiseEscalation = jest.fn(async () => {
      escalated = true;
      return escalationResponse('Blocked');
    });
    await render(
      <TaskDetailScreen
        taskId={22}
        api={makeTasksApi({ get })}
        getToken={async () => 'token'}
        me={AH}
        coordinationApi={makeCoordinationApi(raiseEscalation)}
      />,
    );

    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(screen.getByTestId('escalate-title'), 'Blocked');
    await fireEvent.press(screen.getByTestId('escalate-submit'));

    await waitFor(() =>
      expect(raiseEscalation).toHaveBeenCalledWith(
        'token',
        { item_type: 'TASK', item_id: 22, title: 'Blocked' },
        expect.any(String),
      ),
    );
    await waitFor(() =>
      expect(screen.getByText('Escalated to FCO: ESCALATED_TO_FCO')).toBeTruthy(),
    );
    expect(screen.queryByTestId('escalate-open')).toBeNull();
    expect(get).toHaveBeenCalledTimes(2);
  });

  it('hides escalation on internal, cancelled, completed tasks and for volunteers', async () => {
    const coordinationApi = makeCoordinationApi(jest.fn());
    for (const overrides of [
      { task_type: 'INTERNAL' },
      { cancellation: 'CANCELLED' },
      { accepted_count: 1, completed_count: 1 },
    ] as Partial<TaskItem>[]) {
      const api = makeTasksApi({
        get: jest.fn(async () => ({ task: task(overrides) })),
      });
      const view = await render(
        <TaskDetailScreen
          taskId={22}
          api={api}
          getToken={async () => 'token'}
          me={HEAD}
          coordinationApi={coordinationApi}
        />,
      );
      await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
      expect(screen.queryByTestId('escalate-open')).toBeNull();
      await view.unmount();
    }

    const api = makeTasksApi();
    await render(
      <TaskDetailScreen
        taskId={22}
        api={api}
        getToken={async () => 'token'}
        me={VOLUNTEER}
        coordinationApi={coordinationApi}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(screen.queryByTestId('escalate-open')).toBeNull();
  });

  it('lets a Head escalate a live cross-vertical created task', async () => {
    let escalated = false;
    const progress = () =>
      crossVerticalProgress(escalated ? { escalation: summary() } : {});
    const headDashboard = jest.fn(async () => ({
      review_queue: [],
      tasks: [progress()],
      people: [VOLUNTEER],
      approvals: [],
      cross_vertical_tasks: [progress().task],
      counts: {
        review_queue: 0,
        tasks: 1,
        people: 1,
        approvals: 0,
        cross_vertical_tasks: 1,
      },
      attention: { pending_review: 0, approvals: 0, active_tasks: 1 },
      has_more: {
        review_queue: false,
        tasks: false,
        people: false,
        approvals: false,
        cross_vertical_tasks: false,
      },
    } as DashboardHeadResponse));
    const raiseEscalation = jest.fn(async () => {
      escalated = true;
      return escalationResponse('Generator handoff');
    });
    const api = makeDashboard({ head: headDashboard });

    await render(
      <AhCreatedTaskDetailScreen
        taskId={22}
        me={HEAD}
        coordinationApi={makeCoordinationApi(raiseEscalation)}
        dashboardApi={api}
        tasksApi={makeTasksApi()}
        getToken={async () => 'token'}
      />,
    );

    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(
      screen.getByTestId('escalate-title'),
      'Generator handoff',
    );
    await fireEvent.press(screen.getByTestId('escalate-submit'));

    await waitFor(() =>
      expect(raiseEscalation).toHaveBeenCalledWith(
        'token',
        { item_type: 'TASK', item_id: 22, title: 'Generator handoff' },
        expect.any(String),
      ),
    );
    await waitFor(() =>
      expect(screen.getByText('Escalated to FCO: ESCALATED_TO_FCO')).toBeTruthy(),
    );
    expect(headDashboard).toHaveBeenCalledTimes(2);
  });

  it('lets an AH escalate a live cross-vertical created task from their dashboard', async () => {
    const ahDashboard = jest.fn(async () => ({
      review_queue: [],
      created_tasks: [crossVerticalProgress()],
      volunteers: [VOLUNTEER],
      approvals: [],
      counts: {
        review_queue: 0,
        created_tasks: 1,
        volunteers: 1,
        approvals: 0,
      },
      attention: { pending_review: 0, approvals: 0, active_created_tasks: 1 },
      has_more: {
        review_queue: false,
        created_tasks: false,
        volunteers: false,
        approvals: false,
      },
    } as AhDashboardResponse));
    const raiseEscalation = jest.fn(async () => escalationResponse('Generator handoff'));
    const api = makeDashboard({ ah: ahDashboard });

    await render(
      <AhCreatedTaskDetailScreen
        taskId={22}
        me={AH}
        coordinationApi={makeCoordinationApi(raiseEscalation)}
        dashboardApi={api}
        tasksApi={makeTasksApi()}
        getToken={async () => 'token'}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('escalate-open')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('escalate-open'));
    await fireEvent.changeText(
      screen.getByTestId('escalate-title'),
      'Generator handoff',
    );
    await fireEvent.press(screen.getByTestId('escalate-submit'));

    await waitFor(() =>
      expect(raiseEscalation).toHaveBeenCalledWith(
        'token',
        { item_type: 'TASK', item_id: 22, title: 'Generator handoff' },
        expect.any(String),
      ),
    );
  });
});
