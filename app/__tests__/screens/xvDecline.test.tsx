import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { ApiClient } from '../../src/api/client';
import {
  AhDashboardResponse,
  DashboardHeadResponse,
  ENDPOINTS,
  Person,
  TaskItem,
  TaskProgress,
  taskDeclinePath,
} from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { AhCreatedTaskDetailScreen } from '../../src/screens/AhCreatedTaskDetailScreen';
import { TaskDetailScreen } from '../../src/screens/TaskDetailScreen';
import { HttpTasksApi, TasksApi } from '../../src/tasks/tasksApi';

const CREATOR_HEAD: Person = {
  id: 2,
  name: 'Head One',
  role: 'Head',
  vertical_ids: [1],
};
const RESPONSIBLE_HEAD: Person = {
  id: 8,
  name: 'Head Two',
  role: 'Head',
  vertical_ids: [2],
};
const OTHER_HEAD: Person = { id: 3, name: 'Head Three', role: 'Head', vertical_ids: [3] };
const AH: Person = { id: 4, name: 'AH One', role: 'AH', vertical_ids: [1] };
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
    creator_id: CREATOR_HEAD.id,
    creator_role: 'Head',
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

function progress(overrides: Partial<TaskItem> = {}): TaskProgress {
  return {
    task: task(overrides),
    assignees: [],
  };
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

function makeDashboard(overrides: Partial<DashboardApi> = {}): DashboardApi {
  return {
    approval: jest.fn(),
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

function headDashboard(items: TaskProgress[]): DashboardApi {
  return makeDashboard({
    head: jest.fn(async () => ({
      review_queue: [],
      tasks: items,
      people: [VOLUNTEER],
      approvals: [],
      cross_vertical_tasks: items.map((item) => item.task),
      counts: {
        review_queue: 0,
        tasks: items.length,
        people: 1,
        approvals: 0,
        cross_vertical_tasks: items.length,
      },
      attention: { pending_review: 0, approvals: 0, active_tasks: items.length },
      has_more: {
        review_queue: false,
        tasks: false,
        people: false,
        approvals: false,
        cross_vertical_tasks: false,
      },
    } as DashboardHeadResponse)),
  });
}

function ahDashboard(items: TaskProgress[]): DashboardApi {
  return makeDashboard({
    ah: jest.fn(async () => ({
      review_queue: [],
      created_tasks: items,
      volunteers: [VOLUNTEER],
      approvals: [],
      counts: {
        review_queue: 0,
        created_tasks: items.length,
        volunteers: 1,
        approvals: 0,
      },
      attention: { pending_review: 0, approvals: 0, active_created_tasks: items.length },
      has_more: {
        review_queue: false,
        created_tasks: false,
        volunteers: false,
        approvals: false,
      },
    } as AhDashboardResponse)),
  });
}

async function renderTaskDetail(
  me: Person,
  api: TasksApi,
  onDone?: () => void,
) {
  const view = await render(
    <TaskDetailScreen
      taskId={22}
      api={api}
      getToken={async () => 'token'}
      me={me}
      onDone={onDone}
    />,
  );
  await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
  return view;
}

describe('XN contract and HttpTasksApi decline', () => {
  it('formats the decline path and exposes the endpoint', () => {
    expect(taskDeclinePath(22)).toBe('/tasks/22/decline');
    expect(ENDPOINTS.declineTask.method).toBe('POST');
    expect(ENDPOINTS.declineTask.path).toBe('/tasks/{task_id}/decline');
    expect(ENDPOINTS.declineTask.operation).toBe(
      'decline_task_tasks__task_id__decline_post',
    );
  });

  it('sends the reason with an idempotency header and validates the response', async () => {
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
        text: async () =>
          JSON.stringify({ task_id: 22, declined: true, escalation_id: 9 }),
      };
    }) as unknown as typeof fetch;
    const api = new HttpTasksApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    );

    const response = await api.decline(
      'tok',
      22,
      { reason: 'We cannot staff this.' },
      'key-012345678901',
    );
    expect(response).toEqual({ task_id: 22, declined: true, escalation_id: 9 });
    expect(requests).toHaveLength(1);
    expect(requests[0].url).toBe('https://api.example.test/tasks/22/decline');
    expect(requests[0].method).toBe('POST');
    expect(requests[0].headers['Idempotency-Key']).toBe('key-012345678901');
    expect(JSON.parse(requests[0].body)).toEqual({ reason: 'We cannot staff this.' });

    const badApi = new HttpTasksApi(
      new ApiClient({
        baseUrl: 'https://api.example.test',
        fetchImpl: (async () => ({
          status: 200,
          text: async () => JSON.stringify({ task_id: 22, declined: true }),
        })) as unknown as typeof fetch,
      }),
    );
    await expect(
      badApi.decline('tok', 22, { reason: 'x' }, 'k'),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
  });
});

describe('Head decline of a Head-created cross-vertical task', () => {
  it('offers decline only to the Head of the responsible vertical on a live unaccepted task', async () => {
    const view = await renderTaskDetail(RESPONSIBLE_HEAD, makeTasksApi());
    expect(screen.getByTestId('decline-task-open')).toBeTruthy();
    await view.unmount();

    for (const overrides of [
      { task_type: 'INTERNAL' },
      { source_vertical_id: 2 },
      { cancellation: 'CANCELLED' },
      { accepted_count: 1 },
      { creator_role: 'AH' },
      { creator_role: 'Admin' },
    ] as Partial<TaskItem>[]) {
      const api = makeTasksApi({
        get: jest.fn(async () => ({ task: task(overrides) })),
      });
      const hidden = await renderTaskDetail(RESPONSIBLE_HEAD, api);
      expect(screen.queryByTestId('decline-task-open')).toBeNull();
      await hidden.unmount();
    }

    for (const person of [OTHER_HEAD, CREATOR_HEAD, AH, VOLUNTEER]) {
      const hidden = await renderTaskDetail(person, makeTasksApi());
      expect(screen.queryByTestId('decline-task-open')).toBeNull();
      await hidden.unmount();
    }
  });

  it('declines with a required reason and calls onDone', async () => {
    const decline = jest.fn(async () => ({
      task_id: 22,
      declined: true,
      escalation_id: 9,
    }));
    const onDone = jest.fn();
    await renderTaskDetail(
      RESPONSIBLE_HEAD,
      makeTasksApi({ decline }),
      onDone,
    );

    await fireEvent.press(screen.getByTestId('decline-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('decline-reason-input'),
      '  We cannot staff this.  ',
    );
    await fireEvent.press(screen.getByTestId('decline-task-confirm'));

    await waitFor(() =>
      expect(decline).toHaveBeenCalledWith(
        'token',
        22,
        { reason: 'We cannot staff this.' },
        expect.any(String),
      ),
    );
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
  });

  it('blocks a blank or over-long reason before sending', async () => {
    const decline = jest.fn();
    await renderTaskDetail(RESPONSIBLE_HEAD, makeTasksApi({ decline }));

    await fireEvent.press(screen.getByTestId('decline-task-open'));
    await fireEvent.press(screen.getByTestId('decline-task-confirm'));
    expect(screen.getByText('Enter a decline reason.')).toBeTruthy();
    expect(decline).not.toHaveBeenCalled();

    await fireEvent.changeText(
      screen.getByTestId('decline-reason-input'),
      'x'.repeat(1001),
    );
    await fireEvent.press(screen.getByTestId('decline-task-confirm'));
    expect(screen.getByText(/1000 characters or fewer/)).toBeTruthy();
    expect(decline).not.toHaveBeenCalled();
  });

  it('keeps the task when the Head changes their mind', async () => {
    const decline = jest.fn();
    await renderTaskDetail(RESPONSIBLE_HEAD, makeTasksApi({ decline }));

    await fireEvent.press(screen.getByTestId('decline-task-open'));
    expect(screen.getByTestId('decline-reason-input')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('decline-task-keep'));

    expect(screen.queryByTestId('decline-reason-input')).toBeNull();
    expect(screen.getByTestId('decline-task-open')).toBeTruthy();
    expect(decline).not.toHaveBeenCalled();
  });

  it('reuses the idempotency key on a network retry and shows the server error', async () => {
    const decline = jest
      .fn()
      .mockRejectedValueOnce(new ApiError('network'))
      .mockImplementationOnce(async () => ({
        task_id: 22,
        declined: true,
        escalation_id: 9,
      }));
    const onDone = jest.fn();
    await renderTaskDetail(RESPONSIBLE_HEAD, makeTasksApi({ decline }), onDone);

    await fireEvent.press(screen.getByTestId('decline-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('decline-reason-input'),
      'Try again',
    );
    await fireEvent.press(screen.getByTestId('decline-task-confirm'));
    await waitFor(() =>
      expect(screen.getByText(/Could not reach the server/)).toBeTruthy(),
    );
    await fireEvent.press(screen.getByTestId('decline-task-confirm'));

    await waitFor(() => expect(decline).toHaveBeenCalledTimes(2));
    expect(decline.mock.calls[0][3]).toBe(decline.mock.calls[1][3]);
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
  });

  it('reloads the latest task and shows a conflict message on a conflict', async () => {
    const get = jest.fn(async () => ({ task: task() }));
    const decline = jest.fn(async () => {
      throw new ApiError('conflict', 409, 'CONFLICT');
    });
    await renderTaskDetail(
      RESPONSIBLE_HEAD,
      makeTasksApi({ get, decline }),
    );

    await fireEvent.press(screen.getByTestId('decline-task-open'));
    await fireEvent.changeText(
      screen.getByTestId('decline-reason-input'),
      'Too late',
    );
    await fireEvent.press(screen.getByTestId('decline-task-confirm'));

    await waitFor(() =>
      expect(screen.getByText(/changed on the server/)).toBeTruthy(),
    );
    expect(get).toHaveBeenCalledTimes(2);
  });

  it('shows the control on the receiving Head dashboard and never for the AH creator', async () => {
    const decline = jest.fn();
    const view = await render(
      <AhCreatedTaskDetailScreen
        taskId={22}
        me={RESPONSIBLE_HEAD}
        dashboardApi={headDashboard([progress()])}
        tasksApi={makeTasksApi({ decline })}
        getToken={async () => 'token'}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('decline-task-open')).toBeTruthy());
    await view.unmount();

    const creator = await render(
      <AhCreatedTaskDetailScreen
        taskId={22}
        me={AH}
        dashboardApi={ahDashboard([progress()])}
        tasksApi={makeTasksApi({ decline })}
        getToken={async () => 'token'}
      />,
    );
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(screen.queryByTestId('decline-task-open')).toBeNull();
    await creator.unmount();
  });
});
