import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import {
  AhDashboardResponse,
  ApprovalRequest,
  DashboardHeadResponse,
  Person,
  TaskItem,
  TaskProgress,
} from '../../src/api/contract';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { ApiError } from '../../src/api/errors';
import { getRoleHomeConfig } from '../../src/roles/roleConfig';
import { AhCreatedTaskDetailScreen } from '../../src/screens/AhCreatedTaskDetailScreen';
import { ApprovalDetailScreen } from '../../src/screens/ApprovalDetailScreen';
import { ApprovalsScreen } from '../../src/screens/ApprovalsScreen';
import { CreateTaskScreen } from '../../src/screens/CreateTaskScreen';
import { HeadOverviewScreen } from '../../src/screens/HeadOverviewScreen';
import { TasksApi } from '../../src/tasks/tasksApi';

const AH: Person = { id: 4, name: 'AH One', role: 'AH', vertical_ids: [1] };
const HEAD: Person = { id: 2, name: 'Head One', role: 'Head', vertical_ids: [2] };
const AH_OWN: Person = { id: 3, name: 'AH One', role: 'AH', vertical_ids: [2] };
const VOLUNTEER: Person = {
  id: 7,
  name: 'Volunteer One',
  role: 'Volunteer',
  vertical_ids: [2],
};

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

function progress(): TaskProgress {
  return {
    task: task(),
    assignees: [
      {
        person: VOLUNTEER,
        agreement: 'ACCEPTED',
        work_status: 'IN_PROGRESS',
        cancelled: false,
      },
    ],
  };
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

function makeDashboard(overrides: Record<string, unknown> = {}): DashboardApi {
  return {
    volunteer: jest.fn(),
    ah: jest.fn(async () => ({
      review_queue: [],
      created_tasks: [],
      volunteers: [VOLUNTEER],
      approvals: [],
      counts: { review_queue: 0, created_tasks: 0, volunteers: 1, approvals: 0 },
      attention: { pending_review: 0, approvals: 0, active_created_tasks: 0 },
      has_more: { review_queue: false, created_tasks: false, volunteers: false, approvals: false },
    } as AhDashboardResponse)),
    verticals: jest.fn(async () => ({
      verticals: [
        { id: 1, name: 'Logistics' },
        { id: 2, name: 'Decor' },
      ],
    })),
    ahs: jest.fn(async () => ({ ahs: [{ person_id: 12, name: 'AH Two' }] })),
    heads: jest.fn(async () => ({ heads: [{ person_id: 22, name: 'Head Two' }] })),
    approvals: jest.fn(async () => ({ approvals: [approval()] })),
    approval: jest.fn(async () => ({ approval: approval() })),
    decideApproval: jest.fn(async () => ({
      request_id: 31,
      task_id: 22,
      decision: 'APPROVED',
      message: null,
      decided_by: 2,
      decided_at: '2026-12-10T10:01:00+00:00',
      changed: true,
      notified: 1,
    })),
    head: jest.fn(async () => ({
      review_queue: [],
      tasks: [progress()],
      people: [VOLUNTEER],
      approvals: [approval()],
      cross_vertical_tasks: [task()],
      counts: { review_queue: 0, tasks: 1, people: 1, approvals: 1, cross_vertical_tasks: 1 },
      attention: { pending_review: 0, approvals: 1, active_tasks: 1 },
      has_more: { review_queue: false, tasks: false, people: false, approvals: false, cross_vertical_tasks: false },
    } as DashboardHeadResponse)),
    manager: jest.fn(async () => ({ manager: null })),
    ...overrides,
  } as unknown as DashboardApi;
}

describe('S4 cross-vertical task creation', () => {
  it('creates an EXPLICIT request to a responsible-vertical AH without a mode choice', async () => {
    const dashboardApi = makeDashboard();
    const create = jest.fn(async () => ({ approval_state: 'PENDING', task: task() }));
    const tasksApi = { create } as unknown as TasksApi;
    const onCreated = jest.fn();

    await render(
      <CreateTaskScreen
        me={AH}
        tasksApi={tasksApi}
        dashboardApi={dashboardApi}
        getToken={async () => 'token'}
        onCreated={onCreated}
      />,
    );

    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
    await fireEvent.press(screen.getByText('Another vertical'));
    await fireEvent.press(screen.getByTestId('responsible-vertical-2'));

    await waitFor(() => expect(screen.getByText('AH Two')).toBeTruthy());
    expect(screen.queryByText('Open')).toBeNull();
    expect(screen.queryByText('Explicit')).toBeNull();

    await fireEvent.press(screen.getByText('AH Two'));
    await fireEvent.changeText(screen.getByTestId('create-task-description'), 'Prepare the stage');
    await fireEvent.press(screen.getByTestId('create-task-submit'));

    await waitFor(() => expect(screen.getByText('Sent for approval')).toBeTruthy());
    expect(create).toHaveBeenCalledWith(
      'token',
      expect.objectContaining({
        source_vertical_id: 1,
        task_type: 'CROSS_VERTICAL',
        responsible_vertical_id: 2,
        assignment_mode: 'EXPLICIT',
        assignee_person_ids: [12],
      }),
      expect.any(String),
    );
    expect(onCreated).not.toHaveBeenCalled();
  });

  it('clears the chosen AH when the responsible vertical changes', async () => {
    const dashboardApi = makeDashboard({
      verticals: jest.fn(async () => ({
        verticals: [
          { id: 1, name: 'Logistics' },
          { id: 2, name: 'Decor' },
          { id: 3, name: 'Sound' },
        ],
      })),
      ahs: jest.fn(async (_token: string, verticalId: number) => ({
        ahs:
          verticalId === 2
            ? [{ person_id: 12, name: 'AH Two' }]
            : [{ person_id: 13, name: 'AH Three' }],
      })),
    });
    const create = jest.fn(async () => ({ approval_state: 'PENDING', task: task() }));
    const tasksApi = { create } as unknown as TasksApi;

    await render(
      <CreateTaskScreen
        me={AH}
        tasksApi={tasksApi}
        dashboardApi={dashboardApi}
        getToken={async () => 'token'}
        onCreated={jest.fn()}
      />,
    );

    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
    await fireEvent.press(screen.getByText('Another vertical'));
    await fireEvent.press(screen.getByTestId('responsible-vertical-2'));
    await waitFor(() => expect(screen.getByText('AH Two')).toBeTruthy());
    await fireEvent.press(screen.getByText('AH Two'));

    await fireEvent.press(screen.getByTestId('responsible-vertical-3'));
    await waitFor(() => expect(screen.getByText('AH Three')).toBeTruthy());
    await fireEvent.changeText(screen.getByTestId('create-task-description'), 'Prepare the stage');
    await fireEvent.press(screen.getByTestId('create-task-submit'));

    expect(screen.getByText('Select at least one responsible AH.')).toBeTruthy();
    expect(create).not.toHaveBeenCalled();
  });

  it('lets a Head create a cross-vertical task assigned only to relevant Heads without showing other vertical AHs', async () => {
    const head = jest.fn(async () => ({
      review_queue: [],
      tasks: [],
      people: [AH_OWN, VOLUNTEER],
      approvals: [],
      cross_vertical_tasks: [],
      counts: { review_queue: 0, tasks: 0, people: 2, approvals: 0, cross_vertical_tasks: 0 },
      attention: { pending_review: 0, approvals: 0, active_tasks: 0 },
      has_more: { review_queue: false, tasks: false, people: false, approvals: false, cross_vertical_tasks: false },
    } as DashboardHeadResponse));
    const dashboardApi = makeDashboard({ head });
    const create = jest.fn(async () => ({
      approval_state: 'NOT_REQUIRED',
      task: task({ id: 99, creator_id: 2, creator_role: 'Head' }),
    }));
    const tasksApi = { create } as unknown as TasksApi;
    const onCreated = jest.fn();

    await render(
      <CreateTaskScreen
        me={HEAD}
        tasksApi={tasksApi}
        dashboardApi={dashboardApi}
        getToken={async () => 'token'}
        onCreated={onCreated}
      />,
    );

    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
    await fireEvent.press(screen.getByText('Another vertical'));
    await fireEvent.press(screen.getByTestId('responsible-vertical-1'));
    await waitFor(() => expect(screen.getByText('Assign to Relevant Heads')).toBeTruthy());
    await waitFor(() => expect(screen.getByText('Head Two')).toBeTruthy());
    expect(screen.queryByText('AH Two')).toBeNull();
    expect(screen.queryByText('Responsible AHs')).toBeNull();
    expect(dashboardApi.ahs).not.toHaveBeenCalled();

    await fireEvent.press(screen.getByText('Head Two'));
    await fireEvent.changeText(screen.getByTestId('create-task-description'), 'Prepare the stage');
    await fireEvent.press(screen.getByTestId('create-task-submit'));

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith(99));
    expect(create).toHaveBeenCalledWith(
      'token',
      expect.objectContaining({
        source_vertical_id: 2,
        task_type: 'CROSS_VERTICAL',
        responsible_vertical_id: 1,
        assignment_mode: 'EXPLICIT',
        assignee_person_ids: [22],
      }),
      expect.any(String),
    );
  });

  it('clears the chosen Head when the responsible vertical changes for a Head', async () => {
    const head = jest.fn(async () => ({
      review_queue: [],
      tasks: [],
      people: [AH_OWN, VOLUNTEER],
      approvals: [],
      cross_vertical_tasks: [],
      counts: { review_queue: 0, tasks: 0, people: 2, approvals: 0, cross_vertical_tasks: 0 },
      attention: { pending_review: 0, approvals: 0, active_tasks: 0 },
      has_more: { review_queue: false, tasks: false, people: false, approvals: false, cross_vertical_tasks: false },
    } as DashboardHeadResponse));
    const dashboardApi = makeDashboard({
      head,
      verticals: jest.fn(async () => ({
        verticals: [
          { id: 1, name: 'Logistics' },
          { id: 2, name: 'Decor' },
          { id: 3, name: 'Sound' },
        ],
      })),
      heads: jest.fn(async (_token: string, verticalId: number) => ({
        heads:
          verticalId === 1
            ? [{ person_id: 21, name: 'Head One' }]
            : [{ person_id: 23, name: 'Head Three' }],
      })),
    });
    const create = jest.fn(async () => ({
      approval_state: 'NOT_REQUIRED',
      task: task({ id: 99, creator_id: 2, creator_role: 'Head' }),
    }));
    const tasksApi = { create } as unknown as TasksApi;

    await render(
      <CreateTaskScreen
        me={HEAD}
        tasksApi={tasksApi}
        dashboardApi={dashboardApi}
        getToken={async () => 'token'}
        onCreated={jest.fn()}
      />,
    );

    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
    await fireEvent.press(screen.getByText('Another vertical'));
    await fireEvent.press(screen.getByTestId('responsible-vertical-1'));
    await waitFor(() => expect(screen.getByText('Head One')).toBeTruthy());
    await fireEvent.press(screen.getByText('Head One'));

    await fireEvent.press(screen.getByTestId('responsible-vertical-3'));
    await waitFor(() => expect(screen.getByText('Head Three')).toBeTruthy());
    await fireEvent.changeText(screen.getByTestId('create-task-description'), 'Prepare the stage');
    await fireEvent.press(screen.getByTestId('create-task-submit'));

    expect(screen.getByText('Select at least one relevant Head.')).toBeTruthy();
    expect(create).not.toHaveBeenCalled();
  });

  it('lets a Head create an EXPLICIT internal task for an own-vertical AH', async () => {
    const head = jest.fn(async () => ({
      review_queue: [],
      tasks: [],
      people: [AH_OWN, VOLUNTEER],
      approvals: [],
      cross_vertical_tasks: [],
      counts: { review_queue: 0, tasks: 0, people: 2, approvals: 0, cross_vertical_tasks: 0 },
      attention: { pending_review: 0, approvals: 0, active_tasks: 0 },
      has_more: { review_queue: false, tasks: false, people: false, approvals: false, cross_vertical_tasks: false },
    } as DashboardHeadResponse));
    const dashboardApi = makeDashboard({ head });
    const create = jest.fn(async () => ({
      approval_state: 'NOT_REQUIRED',
      task: task({ id: 98, creator_id: 2, creator_role: 'Head', task_type: 'INTERNAL' }),
    }));
    const tasksApi = { create } as unknown as TasksApi;

    await render(
      <CreateTaskScreen
        me={HEAD}
        tasksApi={tasksApi}
        dashboardApi={dashboardApi}
        getToken={async () => 'token'}
        onCreated={jest.fn()}
      />,
    );

    await waitFor(() => expect(screen.getByText('AHs in your vertical')).toBeTruthy());
    expect(screen.getByText('Volunteers')).toBeTruthy();
    await fireEvent.press(screen.getByText('AH One'));
    await fireEvent.changeText(screen.getByTestId('create-task-description'), 'Review the plan');
    await fireEvent.press(screen.getByTestId('create-task-submit'));

    await waitFor(() =>
      expect(create).toHaveBeenCalledWith(
        'token',
        expect.objectContaining({
          source_vertical_id: 2,
          task_type: 'INTERNAL',
          assignment_mode: 'EXPLICIT',
          assignee_person_ids: [3],
        }),
        expect.any(String),
      ),
    );
  });
});

describe('S4 approval controls', () => {
  it('lists pending requests and opens their detail', async () => {
    const api = makeDashboard();
    const onSelect = jest.fn();
    await render(
      <ApprovalsScreen api={api} getToken={async () => 'token'} onSelectApproval={onSelect} />,
    );

    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(screen.getByText('Pending')).toBeTruthy();
    await fireEvent.press(screen.getByText('Prepare the stage'));
    expect(onSelect).toHaveBeenCalledWith(31);
  });

  it('shows a stale status chip and age on pending approval detail and list', async () => {
    const staleApproval = approval({
      elapsed_seconds: 50000,
      stale: true,
    });
    const api = makeDashboard({
      approvals: jest.fn(async () => ({ approvals: [staleApproval] })),
      approval: jest.fn(async () => ({ approval: staleApproval })),
    });
    const onSelect = jest.fn();
    await render(
      <ApprovalsScreen api={api} getToken={async () => 'token'} onSelectApproval={onSelect} />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('approval-status-31').props.children).toBe('Stale'),
    );
    expect(screen.getByText('Requested by AH One')).toBeTruthy();
    expect(screen.getByText('Logistics → Decor')).toBeTruthy();
    expect(screen.getByTestId('approval-age-31')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('approval-row-31'));
    expect(onSelect).toHaveBeenCalledWith(31);

    const detailApi = makeDashboard({
      approval: jest.fn(async () => ({ approval: staleApproval })),
    });
    const first = await render(
      <ApprovalDetailScreen
        requestId={31}
        api={detailApi}
        getToken={async () => 'token'}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('approval-status').props.children).toBe('Stale'),
    );
    expect(screen.getByText('Requested by AH One')).toBeTruthy();
    expect(screen.getByText('Logistics → Decor')).toBeTruthy();
    expect(screen.getByTestId('approval-age')).toBeTruthy();
    expect(screen.getByText('Approve')).toBeTruthy();
    expect(screen.getByText('Deny')).toBeTruthy();
    expect(screen.getByTestId('approval-message')).toBeTruthy();
    await first.unmount();
  });

  it('hides decision buttons after a decision is already recorded', async () => {
    const api = makeDashboard({
      approval: jest.fn(async () => ({
        approval: approval({ decision: 'APPROVED', decision_message: 'Approved' }),
      })),
    });
    await render(
      <ApprovalDetailScreen
        requestId={31}
        api={api}
        getToken={async () => 'token'}
      />,
    );

    await waitFor(() =>
      expect(screen.getByTestId('approval-status').props.children).toBe(
        'Approved',
      ),
    );
    expect(screen.getAllByText('Approved').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('Approve')).toBeNull();
    expect(screen.queryByText('Deny')).toBeNull();
  });

  it('confirms Deny, sends the optional message, refreshes, and removes controls', async () => {
    let decided = false;
    const api = makeDashboard({
      approval: jest.fn(async () => ({
        approval: approval(decided ? { decision: 'DENIED', decision_message: 'Not yet' } : {}),
      })),
      decideApproval: jest.fn(async () => {
        decided = true;
        return {
          request_id: 31,
          task_id: 22,
          decision: 'DENIED',
          message: 'Not yet',
          decided_by: 2,
          decided_at: '2026-12-10T10:01:00+00:00',
          changed: true,
          notified: 1,
        };
      }),
    });
    await render(
      <ApprovalDetailScreen requestId={31} api={api} getToken={async () => 'token'} />,
    );

    await waitFor(() => expect(screen.getByText('Deny')).toBeTruthy());
    await fireEvent.changeText(screen.getByTestId('approval-message'), 'Not yet');
    await fireEvent.press(screen.getByText('Deny'));
    await fireEvent.press(screen.getByText('Confirm deny'));

    await waitFor(() => expect(screen.getByText('Denied')).toBeTruthy());
    expect(screen.getByTestId('approval-status').props.children).toBe('Denied');
    expect(api.decideApproval).toHaveBeenCalledWith(
      'token',
      31,
      { decision: 'DENIED', message: 'Not yet' },
      expect.any(String),
    );
    expect(screen.queryByText('Approve')).toBeNull();
    expect(screen.queryByText('Deny')).toBeNull();
  });

  it('reuses the idempotency key when retrying the same decision after a network failure', async () => {
    const decideApproval = jest.fn()
      .mockRejectedValueOnce(new ApiError('network'))
      .mockResolvedValue({
        request_id: 31,
        task_id: 22,
        decision: 'APPROVED',
        message: null,
        decided_by: 2,
        decided_at: '2026-12-10T10:01:00+00:00',
        changed: true,
        notified: 1,
      });
    const api = makeDashboard({ decideApproval });
    await render(
      <ApprovalDetailScreen requestId={31} api={api} getToken={async () => 'token'} />,
    );

    await waitFor(() => expect(screen.getByText('Approve')).toBeTruthy());
    await fireEvent.press(screen.getByText('Approve'));
    await waitFor(() => expect(screen.getByText(/Could not reach the server/)).toBeTruthy());
    await fireEvent.press(screen.getByText('Approve'));

    await waitFor(() => expect(decideApproval).toHaveBeenCalledTimes(2));
    expect(decideApproval.mock.calls[0][3]).toBe(decideApproval.mock.calls[1][3]);
  });
});

describe('S4 Head overview and home', () => {
  it('shows vertical overview, approvals and notifications for Head; Admin stays notifications-only', async () => {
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
  });

  it('loads the Head dashboard tasks, progress, people and cross-vertical work', async () => {
    const api = makeDashboard();
    const onSelectTask = jest.fn();
    await render(
      <HeadOverviewScreen api={api} getToken={async () => 'token'} onSelectTask={onSelectTask} />,
    );

    await waitFor(() => expect(screen.getAllByText('Prepare the stage').length).toBeGreaterThan(0));
    expect(screen.getByText(/in progress/)).toBeTruthy();
    expect(screen.getByText('Cross-vertical tasks')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('head-task-22'));
    expect(onSelectTask).toHaveBeenCalledWith(22);
  });

  it('uses the Head dashboard people list in the reassign picker', async () => {
    const api = makeDashboard();
    await render(
      <AhCreatedTaskDetailScreen
        taskId={22}
        me={HEAD}
        dashboardApi={api}
        tasksApi={{} as TasksApi}
        getToken={async () => 'token'}
      />,
    );

    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    await fireEvent.press(screen.getByTestId('reassign-open'));
    await waitFor(() => expect(api.head).toHaveBeenCalledWith('token'));
    expect(screen.getAllByText('Volunteer One').length).toBeGreaterThan(1);
  });
});
