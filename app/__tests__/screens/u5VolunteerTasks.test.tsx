import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { ApiClient } from '../../src/api/client';
import {
  ENDPOINTS,
  TaskItem,
  VolunteerDashboardResponse,
  taskAgreementPath,
  taskClaimsPath,
  taskStatusPath,
} from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { TaskDetailScreen } from '../../src/screens/TaskDetailScreen';
import { VolunteerTasksScreen } from '../../src/screens/VolunteerTasksScreen';
import { HttpTasksApi, TasksApi, allowedTaskActions } from '../../src/tasks/tasksApi';

function makeTask(overrides: Partial<TaskItem> = {}): TaskItem {
  return {
    id: 10,
    proposal_id: null,
    origin: 'MANUAL',
    task_type: 'INTERNAL',
    source_vertical_id: 1,
    responsible_vertical_id: 1,
    creator_id: 4,
    creator_role: 'AH',
    description: 'Set up stage mics',
    assignment_mode: 'EXPLICIT',
    people_needed: 2,
    people_needed_unlimited: false,
    cancellation: 'ACTIVE',
    version: 1,
    accepted_count: 1,
    completed_count: 0,
    my_assignment: { agreement: 'AWAITING', work_status: 'NOT_STARTED' },
    ...overrides,
  };
}

function makeVolunteerDashboard(
  overrides: Partial<VolunteerDashboardResponse> = {},
): VolunteerDashboardResponse {
  return {
    tasks: [makeTask()],
    open_tasks: [
      makeTask({
        id: 11,
        description: 'Unload chairs',
        assignment_mode: 'OPEN',
        my_assignment: null,
      }),
    ],
    notifications: [],
    counts: { tasks: 1, open_tasks: 1, notifications: 0 },
    attention: { unread_notifications: 0, open_tasks: 1, active_tasks: 1 },
    has_more: { tasks: false, open_tasks: false, notifications: false },
    ...overrides,
  };
}

function makeFakeTasksApi(overrides: Partial<TasksApi> = {}): TasksApi {
  return {
    list: jest.fn(async () => ({ tasks: [], limit: 50, offset: 0 })),
    get: jest.fn(async () => ({ task: makeTask() })),
    claim: jest.fn(async () => ({ task_id: 10, assignment_id: 1 })),
    setAgreement: jest.fn(async (_tok, _id, agreement) => ({
      task_id: 10,
      agreement,
    })),
    updateStatus: jest.fn(async (_tok, _id, status) => ({
      task_id: 10,
      work_status: status,
    })),
    create: jest.fn(),
    cancel: jest.fn(),
    decline: jest.fn(),
    edit: jest.fn(),
    reassign: jest.fn(),
    ...overrides,
  };
}

function makeFakeDashboardApi(
  response: VolunteerDashboardResponse = makeVolunteerDashboard(),
): DashboardApi {
  return {
    volunteer: jest.fn(async () => response),
    ah: jest.fn(),
    verticals: jest.fn(async () => ({ verticals: [] })),
    approvals: jest.fn(async () => ({ approvals: [] })),
    approval: jest.fn(),
    decideApproval: jest.fn(),
    head: jest.fn(),
    manager: jest.fn(async () => ({ manager: null })),
    ahs: jest.fn(async () => ({ ahs: [] })),
    heads: jest.fn(async () => ({ heads: [] })),
    admin: jest.fn(),
  };
}

describe('U5 contract and HttpTasksApi mutations', () => {
  it('formats claim, agreement, and status paths', () => {
    expect(taskClaimsPath(10)).toBe('/tasks/10/claims');
    expect(taskAgreementPath(10)).toBe('/tasks/10/agreement');
    expect(taskStatusPath(10)).toBe('/tasks/10/status');
    expect(ENDPOINTS.claimTask.method).toBe('POST');
    expect(ENDPOINTS.setTaskAgreement.method).toBe('POST');
    expect(ENDPOINTS.updateTaskStatus.method).toBe('POST');
  });

  it('validates claim, agreement, and status responses and rejects malformed bodies', async () => {
    const fetchImpl = (async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/claims')) {
        return {
          status: 201,
          text: async () => JSON.stringify({ task_id: 10, assignment_id: 5 }),
        };
      }
      if (url.endsWith('/agreement')) {
        return {
          status: 200,
          text: async () => JSON.stringify({ task_id: 10, agreement: 'ACCEPTED' }),
        };
      }
      return {
        status: 200,
        text: async () => JSON.stringify({ task_id: 10, work_status: 'IN_PROGRESS' }),
      };
    }) as unknown as typeof fetch;

    const api = new HttpTasksApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    );

    expect(await api.claim('tok', 10, 'key-012345678901')).toEqual({
      task_id: 10,
      assignment_id: 5,
    });
    expect(
      await api.setAgreement('tok', 10, 'ACCEPTED', 'key-012345678902'),
    ).toEqual({ task_id: 10, agreement: 'ACCEPTED' });
    expect(
      await api.updateStatus('tok', 10, 'IN_PROGRESS', 'key-012345678903'),
    ).toEqual({ task_id: 10, work_status: 'IN_PROGRESS' });

    const badApi = new HttpTasksApi(
      new ApiClient({
        baseUrl: 'https://api.example.test',
        fetchImpl: (async () => ({
          status: 200,
          text: async () => JSON.stringify({ wrong: true }),
        })) as unknown as typeof fetch,
      }),
    );
    await expect(badApi.claim('tok', 10, 'k')).rejects.toMatchObject({
      kind: 'unexpected_body',
    });
    await expect(
      badApi.setAgreement('tok', 10, 'ACCEPTED', 'k'),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
    await expect(
      badApi.updateStatus('tok', 10, 'IN_PROGRESS', 'k'),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
  });
});

describe('U5 allowedTaskActions state machine', () => {
  it('computes allowed buttons strictly from backend state machine', () => {
    expect(
      allowedTaskActions(
        makeTask({
          my_assignment: { agreement: 'AWAITING', work_status: 'NOT_STARTED' },
        }),
      ),
    ).toEqual({
      canAccept: true,
      canDeny: true,
      canClaim: false,
      canStart: false,
      canComplete: false,
    });

    expect(
      allowedTaskActions(
        makeTask({
          my_assignment: { agreement: 'ACCEPTED', work_status: 'NOT_STARTED' },
        }),
      ),
    ).toEqual({
      canAccept: false,
      canDeny: false,
      canClaim: false,
      canStart: true,
      canComplete: false,
    });

    expect(
      allowedTaskActions(
        makeTask({
          my_assignment: { agreement: 'ACCEPTED', work_status: 'IN_PROGRESS' },
        }),
      ),
    ).toEqual({
      canAccept: false,
      canDeny: false,
      canClaim: false,
      canStart: false,
      canComplete: true,
    });

    expect(
      allowedTaskActions(
        makeTask({
          my_assignment: { agreement: 'ACCEPTED', work_status: 'COMPLETED' },
        }),
      ),
    ).toEqual({
      canAccept: false,
      canDeny: false,
      canClaim: false,
      canStart: false,
      canComplete: false,
    });

    expect(
      allowedTaskActions(
        makeTask({
          assignment_mode: 'OPEN',
          people_needed: 2,
          accepted_count: 1,
          my_assignment: null,
        }),
      ),
    ).toEqual({
      canAccept: false,
      canDeny: false,
      canClaim: true,
      canStart: false,
      canComplete: false,
    });

    // Full OPEN task cannot be claimed
    expect(
      allowedTaskActions(
        makeTask({
          assignment_mode: 'OPEN',
          people_needed: 2,
          accepted_count: 2,
          my_assignment: null,
        }),
      ).canClaim,
    ).toBe(false);
  });
});

describe('U5 VolunteerTasksScreen', () => {
  it('renders My tasks and Open tasks lists, supports pull-to-refresh and tap to open detail', async () => {
    const dashApi = makeFakeDashboardApi();
    const onSelectTask = jest.fn();

    const { rerender } = await render(
      <VolunteerTasksScreen
        mode="myTasks"
        api={dashApi}
        getToken={async () => 'tok'}
        onSelectTask={onSelectTask}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Set up stage mics')).toBeTruthy();
    });
    expect(screen.queryByText('Unload chairs')).toBeNull();

    await fireEvent.press(screen.getByTestId('task-row-10'));
    expect(onSelectTask).toHaveBeenCalledWith(10);

    const list = screen.getByTestId('volunteer-tasks-list');
    await act(async () => {
      list.props.refreshControl.props.onRefresh();
    });
    expect(dashApi.volunteer).toHaveBeenCalledTimes(2);

    await rerender(
      <VolunteerTasksScreen
        mode="openTasks"
        api={dashApi}
        getToken={async () => 'tok'}
        onSelectTask={onSelectTask}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText('Unload chairs')).toBeTruthy();
    });
  });

  it('shows empty state when list is empty', async () => {
    const dashApi = makeFakeDashboardApi(
      makeVolunteerDashboard({ tasks: [], open_tasks: [] }),
    );
    await render(
      <VolunteerTasksScreen
        mode="myTasks"
        api={dashApi}
        getToken={async () => 'tok'}
        onSelectTask={jest.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('No tasks assigned to you yet.')).toBeTruthy();
    });
  });
});

describe('U5 TaskDetailScreen (and APP_SCREENS.md controls)', () => {
  it('hides Accepted / Needed for explicit tasks while keeping the other task details', async () => {
    const api = makeFakeTasksApi({ get: jest.fn(async () => ({ task: makeTask() })) });
    await render(<TaskDetailScreen taskId={10} api={api} getToken={async () => 'tok'} />);

    await waitFor(() => expect(screen.getByText('Set up stage mics')).toBeTruthy());
    expect(screen.queryByText('Accepted / Needed')).toBeNull();
    expect(screen.getByText('Completed')).toBeTruthy();
    expect(screen.getByText('My Assignment')).toBeTruthy();
  });

  it('keeps Accepted / Needed for non-explicit tasks', async () => {
    const api = makeFakeTasksApi({
      get: jest.fn(async () => ({ task: makeTask({ assignment_mode: 'OPEN', people_needed: 3 }) })),
    });
    await render(<TaskDetailScreen taskId={10} api={api} getToken={async () => 'tok'} />);

    await waitFor(() => expect(screen.getByText('Set up stage mics')).toBeTruthy());
    expect(screen.getByText('Accepted / Needed')).toBeTruthy();
    expect(screen.getByText('1 / 3')).toBeTruthy();
  });

  it('shows the assigner name and role only when the explicit assignment includes it', async () => {
    const api = makeFakeTasksApi({ get: jest.fn(async () => ({ task: makeTask({ my_assignment: { agreement: 'AWAITING', work_status: 'NOT_STARTED', assigned_by: { person_id: 4, name: 'AH One', role: 'AH' } } }) })) });
    await render(<TaskDetailScreen taskId={10} api={api} getToken={async () => 'tok'} />);
    await waitFor(() => expect(screen.getByText('ASSIGNED BY')).toBeTruthy());
    expect(screen.getByText('AH One, AH')).toBeTruthy();
  });

  it('accepts, starts, and completes a task, refetching after each success and disabling Accept once accepted', async () => {
    let current = makeTask({
      my_assignment: { agreement: 'AWAITING', work_status: 'NOT_STARTED' },
    });
    const api = makeFakeTasksApi({
      get: jest.fn(async () => ({ task: current })),
      setAgreement: jest.fn(async (_tok, _id, agreement) => {
        current = makeTask({
          accepted_count: 2,
          my_assignment: { agreement, work_status: 'NOT_STARTED' },
        });
        return { task_id: 10, agreement };
      }),
      updateStatus: jest.fn(async (_tok, _id, status) => {
        current = makeTask({
          accepted_count: 2,
          completed_count: status === 'COMPLETED' ? 1 : 0,
          my_assignment: { agreement: 'ACCEPTED', work_status: status },
        });
        return { task_id: 10, work_status: status };
      }),
    });

    await render(
      <TaskDetailScreen taskId={10} api={api} getToken={async () => 'tok'} />,
    );

    await waitFor(() => {
      expect(screen.getByText('Set up stage mics')).toBeTruthy();
    });
    expect(screen.getByText('Accept')).toBeTruthy();
    expect(screen.getByText('Deny')).toBeTruthy();
    expect(screen.queryByText('Start')).toBeNull();
    expect(screen.queryByText('Complete')).toBeNull();

    await fireEvent.press(screen.getByText('Accept'));
    await waitFor(() => {
      expect(screen.getByText('Start')).toBeTruthy();
    });
    expect(screen.queryByText('Accept')).toBeNull();
    expect(screen.queryByText('Deny')).toBeNull();

    await fireEvent.press(screen.getByText('Start'));
    await waitFor(() => {
      expect(screen.getByText('Complete')).toBeTruthy();
    });
    expect(screen.queryByText('Start')).toBeNull();

    await fireEvent.press(screen.getByText('Complete'));
    await waitFor(() => {
      expect(screen.queryByText('Complete')).toBeNull();
    });
    expect(api.get).toHaveBeenCalledTimes(4);
  });

  it('requires confirmation before Deny and calls setAgreement DENIED on confirm', async () => {
    const api = makeFakeTasksApi({
      get: jest
        .fn()
        .mockResolvedValueOnce({
          task: makeTask({
            my_assignment: { agreement: 'AWAITING', work_status: 'NOT_STARTED' },
          }),
        })
        .mockRejectedValueOnce(new ApiError('not_found', 404, 'NOT_FOUND')),
    });
    const onDone = jest.fn();

    await render(
      <TaskDetailScreen
        taskId={10}
        api={api}
        getToken={async () => 'tok'}
        onDone={onDone}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Deny')).toBeTruthy();
    });

    await fireEvent.press(screen.getByText('Deny'));
    expect(api.setAgreement).not.toHaveBeenCalled();
    expect(screen.getByText('Confirm deny')).toBeTruthy();

    await fireEvent.press(screen.getByText('Confirm deny'));
    await waitFor(() => {
      expect(api.setAgreement).toHaveBeenCalledWith(
        'tok',
        10,
        'DENIED',
        expect.any(String),
      );
    });
    await waitFor(() => {
      expect(onDone).toHaveBeenCalledTimes(1);
    });
  });

  it('claims an OPEN task and refetches', async () => {
    let current = makeTask({
      id: 11,
      assignment_mode: 'OPEN',
      people_needed: 3,
      accepted_count: 1,
      my_assignment: null,
    });
    const api = makeFakeTasksApi({
      get: jest.fn(async () => ({ task: current })),
      claim: jest.fn(async () => {
        current = makeTask({
          id: 11,
          assignment_mode: 'OPEN',
          people_needed: 3,
          accepted_count: 2,
          my_assignment: { agreement: 'ACCEPTED', work_status: 'NOT_STARTED' },
        });
        return { task_id: 11, assignment_id: 99 };
      }),
    });

    await render(
      <TaskDetailScreen taskId={11} api={api} getToken={async () => 'tok'} />,
    );

    await waitFor(() => {
      expect(screen.getByText('Claim')).toBeTruthy();
    });
    await fireEvent.press(screen.getByText('Claim'));

    await waitFor(() => {
      expect(screen.getByText('Start')).toBeTruthy();
    });
    expect(screen.queryByText('Claim')).toBeNull();
  });

  it('disables buttons while in flight, reuses identical idempotency key on retry, and refreshes on CONFLICT', async () => {
    let attempt = 0;
    const keys: string[] = [];
    let resolveSecond!: (val: { task_id: number; agreement: string }) => void;

    const api = makeFakeTasksApi({
      get: jest
        .fn()
        .mockResolvedValueOnce({ task: makeTask() })
        .mockResolvedValueOnce({
          task: makeTask({
            version: 2,
            description: 'Updated on server',
          }),
        }),
      setAgreement: jest.fn(async (_tok, _id, _ag, key) => {
        attempt += 1;
        keys.push(key);
        if (attempt === 1) {
          throw new ApiError('network');
        }
        if (attempt === 2) {
          return new Promise((resolve) => {
            resolveSecond = resolve;
          });
        }
        throw new ApiError('conflict', 409, 'CONFLICT');
      }),
    });

    await render(
      <TaskDetailScreen taskId={10} api={api} getToken={async () => 'tok'} />,
    );

    await waitFor(() => {
      expect(screen.getByText('Accept')).toBeTruthy();
    });

    // Attempt 1 fails with network
    await fireEvent.press(screen.getByText('Accept'));
    await waitFor(() => {
      expect(
        screen.getByText(
          'Could not reach the server. Check your connection and try again.',
        ),
      ).toBeTruthy();
    });

    // Attempt 2 (retry) reuses exact same key, and double tap while in flight sends only 1 call
    const acceptButton = screen.getByTestId('task-action-accept');
    await fireEvent.press(acceptButton);
    await fireEvent.press(acceptButton);
    expect(api.setAgreement).toHaveBeenCalledTimes(2);
    expect(keys[0]).toBe(keys[1]);

    await act(async () => {
      resolveSecond({ task_id: 10, agreement: 'ACCEPTED' });
    });

    // Attempt 3: test CONFLICT handling on a fresh screen
    const conflictApi = makeFakeTasksApi({
      get: jest
        .fn()
        .mockResolvedValueOnce({ task: makeTask() })
        .mockResolvedValueOnce({
          task: makeTask({ version: 2, description: 'Changed on server' }),
        }),
      setAgreement: jest.fn(async () => {
        throw new ApiError('conflict', 409, 'CONFLICT');
      }),
    });

    await render(
      <TaskDetailScreen
        taskId={10}
        api={conflictApi}
        getToken={async () => 'tok'}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText('Accept')).toBeTruthy();
    });
    await fireEvent.press(screen.getByText('Accept'));

    await waitFor(() => {
      expect(screen.getByText('Changed on server')).toBeTruthy();
    });
    expect(screen.getByText(/changed on the server/i)).toBeTruthy();
  });
});
