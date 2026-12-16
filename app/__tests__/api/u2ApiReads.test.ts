import { ApiClient, newIdempotencyKey } from '../../src/api/client';
import {
  ENDPOINTS,
  IDEMPOTENCY_HEADER,
  markNotificationReadPath,
  notificationsPath,
  taskPath,
  tasksPath,
} from '../../src/api/contract';
import { ApiError, ApiErrorKind, isApiError } from '../../src/api/errors';
import { HttpDashboardApi } from '../../src/dashboard/dashboardApi';
import { HttpNotificationsApi } from '../../src/notifications/notificationsApi';
import { HttpTasksApi } from '../../src/tasks/tasksApi';

type FetchCall = {
  url: string;
  init?: RequestInit;
};

function makeFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response>,
) {
  const calls: FetchCall[] = [];
  const fetchImpl = (async (
    input: RequestInfo | URL,
    init?: RequestInit,
  ): Promise<Response> => {
    const url = typeof input === 'string' ? input : input.toString();
    calls.push({ url, init });
    return handler(url, init);
  }) as unknown as typeof fetch;
  return { fetchImpl, calls };
}

function jsonResponse(body: unknown, status = 200): Response {
  return {
    status,
    ok: status >= 200 && status < 300,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

function makeTask(overrides: Record<string, unknown> = {}): Record<string, unknown> {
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
    my_assignment: { agreement: 'ACCEPTED', work_status: 'NOT_STARTED' },
    ...overrides,
  };
}

function makeNotification(
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    notification_id: 101,
    event_type: 'TASK_ASSIGNED',
    title: 'Task assigned',
    body: 'Task assigned to you: Set up stage mics',
    deep_link: '/tasks/10',
    created_at: '2026-12-09T10:00:00+00:00',
    read_at: null,
    ...overrides,
  };
}

function makePerson(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: 7,
    name: 'Volunteer One',
    role: 'Volunteer',
    vertical_ids: [1],
    ...overrides,
  };
}

function makeVolunteerDashboard(
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    tasks: [makeTask()],
    open_tasks: [makeTask({ id: 11, assignment_mode: 'OPEN', my_assignment: null })],
    notifications: [makeNotification()],
    counts: { tasks: 1, open_tasks: 1, notifications: 1 },
    attention: { unread_notifications: 1, open_tasks: 1, active_tasks: 1 },
    has_more: { tasks: false, open_tasks: false, notifications: false },
    ...overrides,
  };
}

function makeAhDashboard(
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    review_queue: [],
    created_tasks: [
      {
        task: makeTask({ my_assignment: null }),
        assignees: [
          {
            person: makePerson(),
            agreement: 'AWAITING',
            work_status: 'NOT_STARTED',
            cancelled: false,
          },
        ],
      },
    ],
    volunteers: [makePerson()],
    approvals: [],
    counts: {
      review_queue: 0,
      created_tasks: 1,
      volunteers: 1,
      approvals: 0,
    },
    attention: {
      pending_review: 0,
      approvals: 0,
      active_created_tasks: 1,
    },
    has_more: {
      review_queue: false,
      created_tasks: false,
      volunteers: false,
      approvals: false,
    },
    ...overrides,
  };
}

async function expectUnexpectedBody(fn: () => Promise<unknown>): Promise<void> {
  let caught: unknown;
  try {
    await fn();
  } catch (error) {
    caught = error;
  }
  expect(isApiError(caught)).toBe(true);
  const apiError = caught as ApiError;
  expect(apiError.kind).toBe('unexpected_body');
  expect(apiError.message).toBe('unexpected_body');
}

describe('U2 contract path helpers', () => {
  it('formats notificationsPath with optional unreadOnly', () => {
    expect(notificationsPath()).toBe('/notifications');
    expect(notificationsPath(true)).toBe('/notifications?unread_only=true');
    expect(notificationsPath(false)).toBe('/notifications?unread_only=false');
  });

  it('formats markNotificationReadPath', () => {
    expect(markNotificationReadPath(42)).toBe('/notifications/42/read');
  });

  it('formats tasksPath with optional limit and offset only', () => {
    expect(tasksPath()).toBe('/tasks');
    expect(tasksPath({ limit: 20 })).toBe('/tasks?limit=20');
    expect(tasksPath({ offset: 40 })).toBe('/tasks?offset=40');
    expect(tasksPath({ limit: 20, offset: 40 })).toBe('/tasks?limit=20&offset=40');
  });

  it('formats taskPath', () => {
    expect(taskPath(10)).toBe('/tasks/10');
  });
});

describe('U2 validated API reads', () => {
  it('reads notifications, tolerates unknown extra fields, and handles empty list', async () => {
    const { fetchImpl, calls } = makeFetch((url) => {
      if (url.endsWith('/notifications?unread_only=true')) {
        return jsonResponse({
          notifications: [makeNotification({ future_badge: 'NEW' })],
          future_root_field: 123,
        });
      }
      return jsonResponse({ notifications: [] });
    });

    const api = new HttpNotificationsApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    );

    const unread = await api.list('tok', true);
    expect(unread.notifications).toHaveLength(1);
    expect(unread.notifications[0].notification_id).toBe(101);
    expect(calls[0].url).toBe('https://api.example.test/notifications?unread_only=true');

    const empty = await api.list('tok');
    expect(empty.notifications).toEqual([]);
  });

  it('marks notification read and validates response', async () => {
    const { fetchImpl, calls } = makeFetch(() =>
      jsonResponse({ notification_id: 101, read: true, extra_ok: 'yes' }),
    );
    const api = new HttpNotificationsApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    );

    const key = newIdempotencyKey();
    const res = await api.markRead('tok', 101, key);
    expect(res.notification_id).toBe(101);
    expect(res.read).toBe(true);
    expect(calls[0].url).toBe('https://api.example.test/notifications/101/read');
    const headers = calls[0].init?.headers as Record<string, string>;
    expect(headers[IDEMPOTENCY_HEADER]).toBe(key);
  });

  it('reads tasks list and detail, supports optional/absent/null my_assignment and extra fields', async () => {
    const taskWithoutMyAssignment = makeTask();
    delete taskWithoutMyAssignment.my_assignment;

    const { fetchImpl } = makeFetch((url) => {
      if (url.endsWith('/tasks/10')) {
        return jsonResponse({
          task: makeTask({ my_assignment: null, extra_task_field: true }),
        });
      }
      return jsonResponse({
        tasks: [taskWithoutMyAssignment, makeTask({ id: 12 })],
        limit: 50,
        offset: 0,
        extra_page_field: 'ignored',
      });
    });

    const api = new HttpTasksApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    );

    const list = await api.list('tok', { limit: 50, offset: 0 });
    expect(list.tasks).toHaveLength(2);
    expect(list.tasks[0].my_assignment).toBeUndefined();
    expect(list.tasks[1].my_assignment).toEqual({
      agreement: 'ACCEPTED',
      work_status: 'NOT_STARTED',
    });

    const detail = await api.get('tok', 10);
    expect(detail.task.id).toBe(10);
    expect(detail.task.my_assignment).toBeNull();

    const emptyApi = new HttpTasksApi(
      new ApiClient({
        baseUrl: 'https://api.example.test',
        fetchImpl: makeFetch(() =>
          jsonResponse({ tasks: [], limit: 20, offset: 0 }),
        ).fetchImpl,
      }),
    );
    const empty = await emptyApi.list('tok');
    expect(empty.tasks).toEqual([]);
  });

  it('reads volunteer and AH dashboards including has_more round-trips and extra fields', async () => {
    const { fetchImpl } = makeFetch((url) => {
      if (url.endsWith('/dashboard/volunteer')) {
        return jsonResponse(
          makeVolunteerDashboard({
            has_more: { tasks: true, open_tasks: false, notifications: true },
            extra_dash: 'ok',
          }),
        );
      }
      return jsonResponse(
        makeAhDashboard({
          has_more: {
            review_queue: false,
            created_tasks: true,
            volunteers: true,
            approvals: false,
          },
          extra_ah: 'ok',
        }),
      );
    });

    const api = new HttpDashboardApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    );

    const vol = await api.volunteer('tok');
    expect(vol.has_more).toEqual({
      tasks: true,
      open_tasks: false,
      notifications: true,
    });

    const ah = await api.ah('tok');
    expect(ah.has_more).toEqual({
      review_queue: false,
      created_tasks: true,
      volunteers: true,
      approvals: false,
    });
    expect(ah.created_tasks[0].assignees[0].person.name).toBe('Volunteer One');
  });

  it('rejects non-object bodies, missing required fields, and wrong types without leaking body', async () => {
    const badNotificationBodies: unknown[] = [
      null,
      [],
      'not-an-object',
      {},
      { notifications: 'not-array' },
      {
        notifications: [
          (() => {
            const n = makeNotification();
            delete n.notification_id;
            return n;
          })(),
        ],
      },
      { notifications: [makeNotification({ notification_id: '101' })] },
      { notifications: [makeNotification({ deep_link: 123 })] },
    ];

    for (const body of badNotificationBodies) {
      const api = new HttpNotificationsApi(
        new ApiClient({
          baseUrl: 'https://api.example.test',
          fetchImpl: makeFetch(() => jsonResponse(body)).fetchImpl,
        }),
      );
      await expectUnexpectedBody(() => api.list('tok'));
    }

    const badMarkReadBodies: unknown[] = [
      {},
      { notification_id: '1', read: true },
      { notification_id: 1, read: 'true' },
    ];
    for (const body of badMarkReadBodies) {
      const api = new HttpNotificationsApi(
        new ApiClient({
          baseUrl: 'https://api.example.test',
          fetchImpl: makeFetch(() => jsonResponse(body)).fetchImpl,
        }),
      );
      await expectUnexpectedBody(() => api.markRead('tok', 1, newIdempotencyKey()));
    }

    const badTaskBodies: unknown[] = [
      {},
      { tasks: [], limit: '50', offset: 0 },
      {
        tasks: [
          (() => {
            const t = makeTask();
            delete t.description;
            return t;
          })(),
        ],
        limit: 50,
        offset: 0,
      },
      {
        tasks: [
          (() => {
            const t = makeTask();
            delete t.creator_role;
            return t;
          })(),
        ],
        limit: 50,
        offset: 0,
      },
      {
        tasks: [makeTask({ people_needed_unlimited: 'false' })],
        limit: 50,
        offset: 0,
      },
      {
        tasks: [makeTask({ my_assignment: { agreement: 123, work_status: 'NOT_STARTED' } })],
        limit: 50,
        offset: 0,
      },
    ];
    for (const body of badTaskBodies) {
      const api = new HttpTasksApi(
        new ApiClient({
          baseUrl: 'https://api.example.test',
          fetchImpl: makeFetch(() => jsonResponse(body)).fetchImpl,
        }),
      );
      await expectUnexpectedBody(() => api.list('tok'));
    }

    const badTaskDetail: unknown[] = [{}, { task: makeTask({ id: 'bad' }) }];
    for (const body of badTaskDetail) {
      const api = new HttpTasksApi(
        new ApiClient({
          baseUrl: 'https://api.example.test',
          fetchImpl: makeFetch(() => jsonResponse(body)).fetchImpl,
        }),
      );
      await expectUnexpectedBody(() => api.get('tok', 10));
    }

    const missingVolCount = makeVolunteerDashboard();
    delete (missingVolCount.counts as Record<string, unknown>).tasks;
    const badVolDashBodies: unknown[] = [
      {},
      missingVolCount,
      makeVolunteerDashboard({ has_more: { tasks: 'yes', open_tasks: false, notifications: false } }),
    ];
    for (const body of badVolDashBodies) {
      const api = new HttpDashboardApi(
        new ApiClient({
          baseUrl: 'https://api.example.test',
          fetchImpl: makeFetch(() => jsonResponse(body)).fetchImpl,
        }),
      );
      await expectUnexpectedBody(() => api.volunteer('tok'));
    }

    const missingAhCounts = makeAhDashboard();
    delete missingAhCounts.counts;
    const badAhDashBodies: unknown[] = [
      {},
      missingAhCounts,
      makeAhDashboard({ volunteers: [makePerson({ vertical_ids: ['1'] })] }),
      makeAhDashboard({
        created_tasks: [
          {
            task: makeTask(),
            assignees: [{ person: makePerson(), agreement: 'AWAITING', work_status: 'NOT_STARTED', cancelled: 'no' }],
          },
        ],
      }),
    ];
    for (const body of badAhDashBodies) {
      const api = new HttpDashboardApi(
        new ApiClient({
          baseUrl: 'https://api.example.test',
          fetchImpl: makeFetch(() => jsonResponse(body)).fetchImpl,
        }),
      );
      await expectUnexpectedBody(() => api.ah('tok'));
    }
  });
});

describe('U2 error-code mapping (all 8 server codes)', () => {
  const cases: Array<[number, string, ApiErrorKind]> = [
    [401, 'UNAUTHENTICATED', 'unauthorized'],
    [403, 'FORBIDDEN', 'forbidden'],
    [404, 'NOT_FOUND', 'not_found'],
    [409, 'CONFLICT', 'conflict'],
    [422, 'INVALID_REQUEST', 'validation'],
    [422, 'IDEMPOTENCY_KEY_REUSED', 'validation'],
    [429, 'RATE_LIMITED', 'rate_limited'],
    [500, 'INTERNAL_ERROR', 'server'],
  ];

  it.each(cases)(
    'maps HTTP %i / %s to ApiError(%s) without leaking server text',
    async (status, code, expectedKind) => {
      const secretServerMessage = 'SENSITIVE_INTERNAL_DETAIL_DO_NOT_LEAK';
      const { fetchImpl } = makeFetch(() =>
        jsonResponse(
          {
            error: {
              code,
              message: secretServerMessage,
              request_id: 'req-123',
            },
          },
          status,
        ),
      );
      const client = new ApiClient({
        baseUrl: 'https://api.example.test',
        fetchImpl,
      });

      let caught: unknown;
      try {
        await client.get(ENDPOINTS.tasks, { token: 'tok' });
      } catch (error) {
        caught = error;
      }
      expect(isApiError(caught)).toBe(true);
      const apiError = caught as ApiError;
      expect(apiError.kind).toBe(expectedKind);
      expect(apiError.code).toBe(code);
      expect(apiError.message).toBe(expectedKind);
      expect(apiError.message).not.toContain(secretServerMessage);
    },
  );
});

describe('U2 idempotency key contract', () => {
  it('sends exactly one Idempotency-Key header when provided, none when omitted, and reuses identical key on retry', async () => {
    const { fetchImpl, calls } = makeFetch(() =>
      jsonResponse({ notification_id: 1, read: true }),
    );
    const client = new ApiClient({
      baseUrl: 'https://api.example.test',
      fetchImpl,
    });
    const api = new HttpNotificationsApi(client);

    const actionKey = newIdempotencyKey();
    await api.markRead('tok', 1, actionKey);
    await api.markRead('tok', 1, actionKey);

    const headers1 = calls[0].init?.headers as Record<string, string>;
    const headers2 = calls[1].init?.headers as Record<string, string>;
    const keyHeaders1 = Object.keys(headers1).filter(
      (h) => h.toLowerCase() === 'idempotency-key',
    );
    expect(keyHeaders1).toEqual([IDEMPOTENCY_HEADER]);
    expect(headers1[IDEMPOTENCY_HEADER]).toBe(actionKey);
    expect(headers2[IDEMPOTENCY_HEADER]).toBe(actionKey);

    await client.post(ENDPOINTS.logout, { token: 'tok' });
    const headersNoKey = calls[2].init?.headers as Record<string, string>;
    const keyHeaders3 = Object.keys(headersNoKey).filter(
      (h) => h.toLowerCase() === 'idempotency-key',
    );
    expect(keyHeaders3).toEqual([]);
  });

  it('generates distinct keys matching backend/api/idempotency.py format', () => {
    const k1 = newIdempotencyKey();
    const k2 = newIdempotencyKey();
    expect(k1).not.toBe(k2);
    expect(k1).toMatch(/^[A-Za-z0-9._:-]{16,64}$/);
    expect(k2).toMatch(/^[A-Za-z0-9._:-]{16,64}$/);
  });
});
