import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { ApiClient } from '../../src/api/client';
import {
  AhDashboardResponse,
  DashboardHeadResponse,
  ENDPOINTS,
  Person,
  TaskItem,
  TaskProgress,
  taskReassignPath,
} from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { AhCreatedTaskDetailScreen } from '../../src/screens/AhCreatedTaskDetailScreen';
import {
  FORBIDDEN_MESSAGE,
  NETWORK_MESSAGE,
} from '../../src/screens/messages';
import { HttpTasksApi, TasksApi } from '../../src/tasks/tasksApi';

const CREATOR_AH: Person = {
  id: 4,
  name: 'AH One',
  role: 'AH',
  vertical_ids: [1],
};
const OTHER_AH: Person = { id: 5, name: 'AH Two', role: 'AH', vertical_ids: [1] };
const HEAD: Person = { id: 2, name: 'Head One', role: 'Head', vertical_ids: [1] };
const ADMIN: Person = { id: 1, name: 'Admin One', role: 'Admin', vertical_ids: [1] };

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
        agreement: 'AWAITING',
        work_status: 'NOT_STARTED',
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
    get: jest.fn(async () => ({ task: makeTask() })),
    claim: jest.fn(),
    setAgreement: jest.fn(),
    updateStatus: jest.fn(),
    create: jest.fn(),
    cancel: jest.fn(async () => ({ task_id: 21, cancelled: true })),
    decline: jest.fn(),
    edit: jest.fn(async (_token, _taskId, body) => ({
      task: makeTask({ version: body.expected_version + 1, description: body.description }),
    })),
    reassign: jest.fn(async () => ({ task: makeTask({ version: 2 }) })),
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
    heads: jest.fn(async () => ({ heads: [] })),
    approvals: jest.fn(async () => ({ approvals: [] })),
    approval: jest.fn(),
    decideApproval: jest.fn(),
    head: jest.fn(async () => ({
      review_queue: [],
      tasks: [makeProgress()],
      people: [makePerson({ id: 7 }), makePerson({ id: 9, name: 'Volunteer Three' })],
      approvals: [],
      cross_vertical_tasks: [],
      counts: { review_queue: 0, tasks: 1, people: 2, approvals: 0, cross_vertical_tasks: 0 },
      attention: { pending_review: 0, approvals: 0, active_tasks: 1 },
      has_more: { review_queue: false, tasks: false, people: false, approvals: false, cross_vertical_tasks: false },
    } as DashboardHeadResponse)),
    manager: jest.fn(async () => ({ manager: null })),
    ahs: jest.fn(async () => ({ ahs: [] })),
    admin: jest.fn(),
  };
}

async function renderDetail(
  me: Person | null,
  tasksApi: TasksApi,
  dashboardApi: DashboardApi = makeFakeDashboardApi(),
  task: TaskItem = makeTask(),
) {
  const view = await render(
    <AhCreatedTaskDetailScreen
      taskId={task.id}
      me={me}
      dashboardApi={dashboardApi}
      tasksApi={tasksApi}
      getToken={async () => 'tok'}
    />,
  );
  await waitFor(() => {
    expect(screen.getByText(task.description)).toBeTruthy();
  });
  return view;
}

describe('S2 contract and HttpTasksApi edit/reassign', () => {
  it('formats the reassign path and exposes both mutating endpoints', () => {
    expect(taskReassignPath(21)).toBe('/tasks/21/reassign');
    expect(ENDPOINTS.editTask.method).toBe('PATCH');
    expect(ENDPOINTS.editTask.path).toBe('/tasks/{task_id}');
    expect(ENDPOINTS.reassignTask.method).toBe('POST');
    expect(ENDPOINTS.reassignTask.path).toBe('/tasks/{task_id}/reassign');
  });

  it('sends PATCH and POST bodies with the idempotency header and validates responses', async () => {
    const requests: Array<{
      url: string;
      method: string;
      headers: Record<string, string>;
      body: string;
    }> = [];
    const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      requests.push({
        url: typeof input === 'string' ? input : input.toString(),
        method: init?.method ?? 'GET',
        headers: (init?.headers ?? {}) as Record<string, string>,
        body: String(init?.body ?? ''),
      });
      return {
        status: 200,
        text: async () => JSON.stringify({ task: makeTask({ version: 2 }) }),
      };
    }) as unknown as typeof fetch;

    const api = new HttpTasksApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    );

    const edited = await api.edit(
      'tok',
      21,
      { expected_version: 1, description: 'Edited' },
      'edit-key-0123456789',
    );
    const reassigned = await api.reassign(
      'tok',
      21,
      { expected_version: 2, add: [9], remove: [7] },
      'reassign-key-012345',
    );

    expect(edited.task.version).toBe(2);
    expect(reassigned.task.id).toBe(21);
    expect(requests[0].method).toBe('PATCH');
    expect(requests[0].url).toBe('https://api.example.test/tasks/21');
    expect(JSON.parse(requests[0].body)).toEqual({
      expected_version: 1,
      description: 'Edited',
    });
    expect(requests[0].headers['Idempotency-Key']).toBe('edit-key-0123456789');
    expect(requests[1].method).toBe('POST');
    expect(requests[1].url).toBe('https://api.example.test/tasks/21/reassign');
    expect(JSON.parse(requests[1].body)).toEqual({
      expected_version: 2,
      add: [9],
      remove: [7],
    });
    expect(requests[1].headers['Idempotency-Key']).toBe('reassign-key-012345');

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
      badApi.edit('tok', 21, { expected_version: 1 }, 'edit-key-0123456789'),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
    await expect(
      badApi.reassign(
        'tok',
        21,
        { expected_version: 1, add: [9] },
        'reassign-key-012345',
      ),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
  });
});

describe('S2 edit/reassign visibility', () => {
  const managers: Array<[string, Person]> = [
    ['AH creator', CREATOR_AH],
    ['Head', HEAD],
    ['Admin', ADMIN],
  ];

  it.each(managers)('shows the controls for the %s', async (_label, me) => {
    await renderDetail(me, makeFakeTasksApi());
    expect(screen.getByTestId('edit-task-open')).toBeTruthy();
    expect(screen.getByTestId('reassign-open')).toBeTruthy();
  });

  it('hides the controls for another AH', async () => {
    await renderDetail(OTHER_AH, makeFakeTasksApi());
    expect(screen.queryByTestId('edit-task-open')).toBeNull();
    expect(screen.queryByTestId('reassign-open')).toBeNull();
  });

  it('hides the controls for a cancelled task', async () => {
    await renderDetail(
      CREATOR_AH,
      makeFakeTasksApi(),
      makeFakeDashboardApi(
        makeAhDashboard({
          created_tasks: [makeProgress({ task: makeTask({ cancellation: 'CANCELLED' }) })],
        }),
      ),
      makeTask({ cancellation: 'CANCELLED' }),
    );
    expect(screen.queryByTestId('edit-task-open')).toBeNull();
    expect(screen.queryByTestId('reassign-open')).toBeNull();
  });
});

describe('S2 edit task', () => {
  it('saves with the loaded version and reuses one key when the user retries', async () => {
    let attempt = 0;
    const keys: string[] = [];
    const tasksApi = makeFakeTasksApi({
      edit: jest.fn(async (_token, _taskId, body, key) => {
        attempt += 1;
        keys.push(key);
        if (attempt === 1) {
          throw new ApiError('network');
        }
        return {
          task: makeTask({
            version: body.expected_version + 1,
            description: body.description,
          }),
        };
      }),
    });
    await renderDetail(CREATOR_AH, tasksApi);

    await fireEvent.press(screen.getByTestId('edit-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('edit-task-description'),
      'Bring the spare generator',
    );
    await fireEvent.press(screen.getByTestId('edit-task-save'));

    await waitFor(() => {
      expect(screen.getByText(NETWORK_MESSAGE)).toBeTruthy();
    });
    await fireEvent.press(screen.getByTestId('edit-task-save'));

    await waitFor(() => {
      expect(tasksApi.edit).toHaveBeenCalledTimes(2);
    });
    expect(keys[0]).toBe(keys[1]);
    expect(tasksApi.edit).toHaveBeenLastCalledWith(
      'tok',
      21,
      { expected_version: 1, description: 'Bring the spare generator' },
      keys[0],
    );
    await waitFor(() => {
      expect(screen.getByText('Bring the spare generator')).toBeTruthy();
    });
    expect(screen.queryByTestId('edit-task-description')).toBeNull();
  });

  it('saves a changed people_needed for an open task', async () => {
    const edit = jest.fn(async (_token, _taskId, body) => ({
      task: makeTask({
        assignment_mode: 'OPEN',
        people_needed: body.people_needed ?? 3,
        version: body.expected_version + 1,
      }),
    }));
    await renderDetail(
      CREATOR_AH,
      makeFakeTasksApi({ edit }),
      makeFakeDashboardApi(
        makeAhDashboard({
          created_tasks: [
            makeProgress({
              task: makeTask({ assignment_mode: 'OPEN', people_needed: 3 }),
            }),
          ],
        }),
      ),
      makeTask({ assignment_mode: 'OPEN', people_needed: 3 }),
    );

    await fireEvent.press(screen.getByTestId('edit-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('edit-task-people-needed'),
      '5',
    );
    await fireEvent.press(screen.getByTestId('edit-task-save'));

    await waitFor(() => {
      expect(edit).toHaveBeenCalledWith(
        'tok',
        21,
        { expected_version: 1, people_needed: 5 },
        expect.any(String),
      );
    });
  });

  it('ignores a second Save tap while the request is in flight', async () => {
    let resolve!: (value: { task: TaskItem }) => void;
    const edit = jest.fn(
      async () =>
        new Promise<{ task: TaskItem }>((done) => {
          resolve = done;
        }),
    );
    await renderDetail(CREATOR_AH, makeFakeTasksApi({ edit }));

    await fireEvent.press(screen.getByTestId('edit-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('edit-task-description'),
      'Bring cables',
    );
    await fireEvent.press(screen.getByTestId('edit-task-save'));
    await fireEvent.press(screen.getByTestId('edit-task-save'));

    expect(edit).toHaveBeenCalledTimes(1);
    await act(async () => {
      resolve({ task: makeTask({ version: 2, description: 'Bring cables' }) });
    });
  });

  it('on a stale version shows the exact message and applies again with a new version and key', async () => {
    const calls: Array<{ body: { expected_version: number; description?: string }; key: string }> = [];
    const tasksApi = makeFakeTasksApi({
      get: jest.fn(async () => ({
        task: makeTask({ version: 2, description: 'Server changed' }),
      })),
      edit: jest.fn(async (_token, _taskId, body, key) => {
        calls.push({ body, key });
        if (calls.length === 1) {
          throw new ApiError('conflict', 409, 'CONFLICT');
        }
        return {
          task: makeTask({ version: 3, description: body.description }),
        };
      }),
    });
    await renderDetail(CREATOR_AH, tasksApi);

    await fireEvent.press(screen.getByTestId('edit-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('edit-task-description'),
      'My draft',
    );
    await fireEvent.press(screen.getByTestId('edit-task-save'));

    await waitFor(() => {
      expect(
        screen.getByText('This task changed. Your changes were not saved.'),
      ).toBeTruthy();
    });
    expect(screen.getByTestId('edit-task-reload')).toBeTruthy();
    expect(screen.getByTestId('edit-task-apply-again')).toBeTruthy();

    await fireEvent.press(screen.getByTestId('edit-task-apply-again'));

    await waitFor(() => {
      expect(tasksApi.edit).toHaveBeenCalledTimes(2);
    });
    expect(calls[1].body.expected_version).toBe(2);
    expect(calls[1].body.description).toBe('My draft');
    expect(calls[1].key).not.toBe(calls[0].key);
    await waitFor(() => {
      expect(screen.getByText('My draft')).toBeTruthy();
    });
  });

  it('Reload drops the edits and shows the server version', async () => {
    const tasksApi = makeFakeTasksApi({
      get: jest.fn(async () => ({
        task: makeTask({ version: 2, description: 'Server changed' }),
      })),
      edit: jest.fn(async () => {
        throw new ApiError('conflict', 409, 'CONFLICT');
      }),
    });
    await renderDetail(CREATOR_AH, tasksApi);

    await fireEvent.press(screen.getByTestId('edit-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('edit-task-description'),
      'My draft',
    );
    await fireEvent.press(screen.getByTestId('edit-task-save'));
    await waitFor(() => {
      expect(screen.getByTestId('edit-task-reload')).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId('edit-task-reload'));

    expect(screen.getByTestId('edit-task-description').props.value).toBe(
      'Server changed',
    );
    expect(
      screen.queryByText('This task changed. Your changes were not saved.'),
    ).toBeNull();
  });

  it('asks before discarding changed fields', async () => {
    await renderDetail(CREATOR_AH, makeFakeTasksApi());

    await fireEvent.press(screen.getByTestId('edit-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('edit-task-description'),
      'Unsaved wording',
    );
    await fireEvent.press(screen.getByTestId('edit-task-discard'));

    expect(screen.getByText('Discard your changes?')).toBeTruthy();
    expect(screen.getByTestId('edit-task-description')).toBeTruthy();

    await fireEvent.press(screen.getByTestId('edit-task-discard-confirm'));

    expect(screen.queryByTestId('edit-task-description')).toBeNull();
    expect(screen.getByText('Set up sound')).toBeTruthy();
  });

  it('keeps the form usable after a FORBIDDEN refusal', async () => {
    const tasksApi = makeFakeTasksApi({
      edit: jest.fn(async () => {
        throw new ApiError('forbidden', 403, 'FORBIDDEN');
      }),
    });
    await renderDetail(CREATOR_AH, tasksApi);

    await fireEvent.press(screen.getByTestId('edit-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('edit-task-description'),
      'Not mine to edit',
    );
    await fireEvent.press(screen.getByTestId('edit-task-save'));

    await waitFor(() => {
      expect(screen.getByText(FORBIDDEN_MESSAGE)).toBeTruthy();
    });
    expect(screen.getByTestId('edit-task-description')).toBeTruthy();
    expect(screen.getByTestId('edit-task-save')).toBeTruthy();
  });
});

describe('S2 reassign', () => {
  it('replaces the chosen assignee with another volunteer after confirmation', async () => {
    const updated = makeAhDashboard({
      created_tasks: [
        makeProgress({
          task: makeTask({ version: 2 }),
          assignees: [
            {
              person: makePerson({ id: 9, name: 'Volunteer Three' }),
              agreement: 'AWAITING',
              work_status: 'NOT_STARTED',
              cancelled: false,
            },
          ],
        }),
      ],
    });
    const dashboardApi: DashboardApi = {
      volunteer: jest.fn(),
      ah: jest
        .fn()
        .mockResolvedValueOnce(makeAhDashboard())
        .mockResolvedValue(updated),
      verticals: jest.fn(async () => ({ verticals: [] })),
      heads: jest.fn(async () => ({ heads: [] })),
      approvals: jest.fn(async () => ({ approvals: [] })),
      approval: jest.fn(),
      decideApproval: jest.fn(),
      head: jest.fn(),
      manager: jest.fn(async () => ({ manager: null })),
      ahs: jest.fn(async () => ({ ahs: [] })),
      admin: jest.fn(),
    };
    const tasksApi = makeFakeTasksApi();
    await renderDetail(CREATOR_AH, tasksApi, dashboardApi);

    await fireEvent.press(screen.getByTestId('reassign-open'));
    await fireEvent.press(screen.getByTestId('reassign-remove-7'));
    await fireEvent.press(screen.getByTestId('reassign-add-9'));
    await fireEvent.press(screen.getByTestId('reassign-confirm'));

    await waitFor(() => {
      expect(tasksApi.reassign).toHaveBeenCalledWith(
        'tok',
        21,
        { expected_version: 1, add: [9], remove: [7] },
        expect.any(String),
      );
    });
    await waitFor(() => {
      expect(dashboardApi.ah).toHaveBeenCalledTimes(2);
      expect(screen.getByText('Volunteer Three')).toBeTruthy();
    });
  });

  it('does not send without one person to replace and one replacement', async () => {
    const tasksApi = makeFakeTasksApi();
    await renderDetail(CREATOR_AH, tasksApi);

    await fireEvent.press(screen.getByTestId('reassign-open'));
    expect(screen.getByText('Choose the person to replace.')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('reassign-remove-7'));
    expect(screen.getByText('Choose a replacement volunteer.')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('reassign-confirm'));
    expect(tasksApi.reassign).not.toHaveBeenCalled();
  });
});
