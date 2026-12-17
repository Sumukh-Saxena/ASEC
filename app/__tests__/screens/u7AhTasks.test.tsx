import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { ApiClient } from '../../src/api/client';
import {
  AhDashboardResponse,
  ENDPOINTS,
  Person,
  TaskItem,
  TaskProgress,
  taskCancelPath,
} from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { AhCreatedTaskDetailScreen } from '../../src/screens/AhCreatedTaskDetailScreen';
import { AhCreatedTasksScreen } from '../../src/screens/AhCreatedTasksScreen';
import { CreateTaskScreen } from '../../src/screens/CreateTaskScreen';
import { HttpTasksApi, TasksApi } from '../../src/tasks/tasksApi';

function makePerson(overrides: Partial<Person> = {}): Person {
  return {
    id: 7,
    name: 'Volunteer One',
    role: 'Volunteer',
    vertical_ids: [1],
    ...overrides,
  };
}

function makeTask(overrides: Partial<TaskItem> = {}): TaskItem {
  return {
    id: 21,
    proposal_id: null,
    origin: 'MANUAL',
    task_type: 'INTERNAL',
    source_vertical_id: 1,
    responsible_vertical_id: 1,
    creator_id: 4,
    creator_role: 'AH',
    description: 'Set up sound',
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

function makeProgress(overrides: Partial<TaskProgress> = {}): TaskProgress {
  return {
    task: makeTask(),
    assignees: [
      {
        person: makePerson(),
        agreement: 'ACCEPTED',
        work_status: 'IN_PROGRESS',
        cancelled: false,
      },
    ],
    ...overrides,
  };
}

function makeAhDashboard(
  overrides: Partial<AhDashboardResponse> = {},
): AhDashboardResponse {
  return {
    review_queue: [],
    created_tasks: [makeProgress()],
    volunteers: [
      makePerson({ id: 7, name: 'Volunteer One' }),
      makePerson({ id: 9, name: 'Volunteer Three' }),
    ],
    approvals: [],
    counts: { review_queue: 0, created_tasks: 1, volunteers: 2, approvals: 0 },
    attention: { pending_review: 0, approvals: 0, active_created_tasks: 1 },
    has_more: {
      review_queue: false,
      created_tasks: false,
      volunteers: false,
      approvals: false,
    },
    ...overrides,
  };
}

function makeFakeTasksApi(overrides: Partial<TasksApi> = {}): TasksApi {
  return {
    list: jest.fn(),
    get: jest.fn(),
    claim: jest.fn(),
    setAgreement: jest.fn(),
    updateStatus: jest.fn(),
    create: jest.fn(async () => ({
      approval_state: 'NOT_REQUIRED',
      task: makeTask({ id: 99 }),
    })),
    cancel: jest.fn(async () => ({ task_id: 21, cancelled: true })),
    decline: jest.fn(),
    edit: jest.fn(),
    reassign: jest.fn(),
    ...overrides,
  };
}

function makeFakeDashboardApi(
  response: AhDashboardResponse = makeAhDashboard(),
): DashboardApi {
  return {
    volunteer: jest.fn(),
    ah: jest.fn(async () => response),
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

describe('U7 contract and HttpTasksApi create/cancel', () => {
  it('formats cancel path and exposes create/cancel endpoints', () => {
    expect(taskCancelPath(21)).toBe('/tasks/21/cancel');
    expect(ENDPOINTS.createTask.method).toBe('POST');
    expect(ENDPOINTS.createTask.path).toBe('/tasks');
    expect(ENDPOINTS.cancelTask.method).toBe('POST');
  });

  it('validates create and cancel responses and rejects malformed bodies', async () => {
    const fetchImpl = (async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/cancel')) {
        return {
          status: 200,
          text: async () => JSON.stringify({ task_id: 21, cancelled: true }),
        };
      }
      return {
        status: 201,
        text: async () =>
          JSON.stringify({ approval_state: 'NOT_REQUIRED', task: makeTask() }),
      };
    }) as unknown as typeof fetch;

    const api = new HttpTasksApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    );

    const created = await api.create(
      'tok',
      {
        source_vertical_id: 1,
        task_type: 'INTERNAL',
        assignment_mode: 'EXPLICIT',
        description: 'Set up sound',
        assignee_person_ids: [7],
      },
      'key-012345678901',
    );
    expect(created.task.id).toBe(21);

    const cancelled = await api.cancel('tok', 21, 'No longer needed', 'key-012345678902');
    expect(cancelled).toEqual({ task_id: 21, cancelled: true });

    const badApi = new HttpTasksApi(
      new ApiClient({
        baseUrl: 'https://api.example.test',
        fetchImpl: (async () => ({
          status: 200,
          text: async () => JSON.stringify({ bad: true }),
        })) as unknown as typeof fetch,
      }),
    );
    await expect(
      badApi.create(
        'tok',
        {
          source_vertical_id: 1,
          task_type: 'INTERNAL',
          assignment_mode: 'EXPLICIT',
          description: 'X',
          assignee_person_ids: [7],
        },
        'k',
      ),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
    await expect(badApi.cancel('tok', 21, 'reason', 'k')).rejects.toMatchObject({
      kind: 'unexpected_body',
    });
  });
});

describe('U7 CreateTaskScreen (and APP_SCREENS.md controls)', () => {
  const ahMe: Person = {
    id: 4,
    name: 'AH One',
    role: 'AH',
    vertical_ids: [1, 2],
  };

  it('validates empty description and missing assignees before sending', async () => {
    const tasksApi = makeFakeTasksApi();
    const dashApi = makeFakeDashboardApi();

    await render(
      <CreateTaskScreen
        me={ahMe}
        tasksApi={tasksApi}
        dashboardApi={dashApi}
        getToken={async () => 'tok'}
        onCreated={jest.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Volunteer One')).toBeTruthy();
    });

    // Empty description -> blocked locally
    await fireEvent.press(screen.getByText('Create task'));
    expect(screen.getByText(/enter a task description/i)).toBeTruthy();
    expect(tasksApi.create).not.toHaveBeenCalled();

    // Description filled, no volunteers picked -> blocked locally
    await fireEvent.changeText(
      screen.getByTestId('create-task-description'),
      'Bring cables',
    );
    await fireEvent.press(screen.getByText('Create task'));
    expect(screen.getByText(/select at least one volunteer/i)).toBeTruthy();
    expect(tasksApi.create).not.toHaveBeenCalled();
  });

  it('creates EXPLICIT task, prevents double-tap duplicate, reuses key on retry, and navigates to created task', async () => {
    let attempt = 0;
    const keys: string[] = [];
    let resolveSecond!: (val: { approval_state: string; task: TaskItem }) => void;

    const tasksApi = makeFakeTasksApi({
      create: jest.fn(async (_tok, _body, key) => {
        attempt += 1;
        keys.push(key);
        if (attempt === 1) {
          throw new ApiError('network');
        }
        return new Promise((resolve) => {
          resolveSecond = resolve;
        });
      }),
    });
    const dashApi = makeFakeDashboardApi();
    const onCreated = jest.fn();

    await render(
      <CreateTaskScreen
        me={ahMe}
        tasksApi={tasksApi}
        dashboardApi={dashApi}
        getToken={async () => 'tok'}
        onCreated={onCreated}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Volunteer One')).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId('vertical-chip-2'));
    await fireEvent.changeText(
      screen.getByTestId('create-task-description'),
      'Bring cables',
    );
    await fireEvent.press(screen.getByText('Volunteer One'));

    // First submit fails with network
    const submitBtn = screen.getByTestId('create-task-submit');
    await fireEvent.press(submitBtn);
    await waitFor(() => {
      expect(
        screen.getByText(
          'Could not reach the server. Check your connection and try again.',
        ),
      ).toBeTruthy();
    });

    // Retry + double tap -> 1 more call (2 total) with identical key
    await fireEvent.press(submitBtn);
    await fireEvent.press(submitBtn);
    expect(tasksApi.create).toHaveBeenCalledTimes(2);
    expect(keys[0]).toBe(keys[1]);
    expect(tasksApi.create).toHaveBeenLastCalledWith(
      'tok',
      {
        source_vertical_id: 2,
        task_type: 'INTERNAL',
        assignment_mode: 'EXPLICIT',
        description: 'Bring cables',
        assignee_person_ids: [7],
      },
      keys[0],
    );

    await act(async () => {
      resolveSecond({
        approval_state: 'NOT_REQUIRED',
        task: makeTask({ id: 99 }),
      });
    });

    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledWith(99);
    });
  });

  it('supports OPEN assignment mode with people_needed', async () => {
    const tasksApi = makeFakeTasksApi();
    const dashApi = makeFakeDashboardApi();
    const onCreated = jest.fn();

    await render(
      <CreateTaskScreen
        me={ahMe}
        tasksApi={tasksApi}
        dashboardApi={dashApi}
        getToken={async () => 'tok'}
        onCreated={onCreated}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Volunteer One')).toBeTruthy();
    });

    await fireEvent.press(screen.getByText('Open'));
    await fireEvent.changeText(
      screen.getByTestId('create-task-description'),
      'Move chairs',
    );
    await fireEvent.changeText(screen.getByTestId('create-task-people-needed'), '3');
    await fireEvent.press(screen.getByTestId('create-task-submit'));

    await waitFor(() => {
      expect(tasksApi.create).toHaveBeenCalledWith(
        'tok',
        {
          source_vertical_id: 1,
          task_type: 'INTERNAL',
          assignment_mode: 'OPEN',
          description: 'Move chairs',
          assignee_person_ids: [],
          people_needed: 3,
        },
        expect.any(String),
      );
    });
    expect(onCreated).toHaveBeenCalledWith(99);
  });
});

describe('U7 AhCreatedTasksScreen & AhCreatedTaskDetailScreen', () => {
  it('lists created tasks, supports pull-to-refresh, and opens detail', async () => {
    const dashApi = makeFakeDashboardApi();
    const onSelectTask = jest.fn();

    await render(
      <AhCreatedTasksScreen
        api={dashApi}
        getToken={async () => 'tok'}
        onSelectTask={onSelectTask}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Set up sound')).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId('created-task-row-21'));
    expect(onSelectTask).toHaveBeenCalledWith(21);

    const list = screen.getByTestId('created-tasks-list');
    await act(async () => {
      list.props.refreshControl.props.onRefresh();
    });
    expect(dashApi.ah).toHaveBeenCalledTimes(2);
  });

  it('shows volunteer progress and cancels active task after confirmation', async () => {
    const dashApi = makeFakeDashboardApi();
    const tasksApi = makeFakeTasksApi();
    const onCancelled = jest.fn();

    await render(
      <AhCreatedTaskDetailScreen
        taskId={21}
        dashboardApi={dashApi}
        tasksApi={tasksApi}
        getToken={async () => 'tok'}
        onCancelled={onCancelled}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Set up sound')).toBeTruthy();
    });
    expect(screen.getByText('Volunteer One')).toBeTruthy();
    expect(screen.getByText(/ACCEPTED · IN_PROGRESS/)).toBeTruthy();

    await fireEvent.press(screen.getByText('Cancel task'));
    expect(tasksApi.cancel).not.toHaveBeenCalled();

    await fireEvent.changeText(
      screen.getByTestId('cancel-reason-input'),
      'Event rescheduled',
    );
    await fireEvent.press(screen.getByText('Confirm cancel'));

    await waitFor(() => {
      expect(tasksApi.cancel).toHaveBeenCalledWith(
        'tok',
        21,
        'Event rescheduled',
        expect.any(String),
      );
    });
    expect(onCancelled).toHaveBeenCalledTimes(1);
  });
});
