import { ApiClient } from '../../src/api/client';
import { ENDPOINTS } from '../../src/api/contract';
import { HttpDashboardApi } from '../../src/dashboard/dashboardApi';

function makeAdminDashboard(): Record<string, unknown> {
  return {
    messages: { total: 30, last_24h: 4, unknown_sender_last_24h: 2 },
    buckets: { PENDING: 3, PROCESSED: 12 },
    relevance: { relevant: 8, irrelevant: 2, failed: 1, unclassified: 1 },
    proposals: { pending_review: 2, accepted: 9, rejected: 1 },
    tasks: {
      total: 8,
      by_status: { NOT_STARTED: 3, IN_PROGRESS: 2, COMPLETED: 3 },
      by_vertical: [
        {
          vertical_id: 1,
          total: 5,
          by_status: { NOT_STARTED: 2, COMPLETED: 3 },
        },
      ],
    },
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
}

function makeApi(body: unknown) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({
      url: typeof input === 'string' ? input : input.toString(),
      init,
    });
    return {
      status: 200,
      ok: true,
      text: async () => JSON.stringify(body),
    } as unknown as Response;
  }) as unknown as typeof fetch;
  return {
    api: new HttpDashboardApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    ),
    calls,
  };
}

describe('Admin dashboard API contract', () => {
  it('uses the session-bearing GET /dashboard/admin endpoint', () => {
    expect(ENDPOINTS.adminDashboard).toEqual({
      method: 'GET',
      path: '/dashboard/admin',
      operation: 'admin_dashboard_dashboard_admin_get',
      sessionBearing: true,
    });
  });

  it('reads the read-only Admin dashboard payload with the session token', async () => {
    const body = makeAdminDashboard();
    const { api, calls } = makeApi(body);

    await expect(api.admin('session-token')).resolves.toEqual(body);

    expect(calls).toHaveLength(1);
    expect(calls[0].url).toMatch(/\/dashboard\/admin$/);
    expect(calls[0].init?.method).toBe('GET');
    expect(calls[0].init?.headers).toMatchObject({
      Authorization: 'Bearer session-token',
    });
  });

  it('rejects malformed Admin dashboard payloads as unexpected_body', async () => {
    const missingSystem = makeAdminDashboard();
    delete missingSystem.system;
    const badSystem = makeAdminDashboard();
    badSystem.system = { processing_paused: 'no', delivery_paused: false };
    const badVertical = makeAdminDashboard();
    badVertical.tasks = {
      total: 8,
      by_status: { NOT_STARTED: 3 },
      by_vertical: [{ vertical_id: 1, by_status: { NOT_STARTED: 3 } }],
    };
    const badBacklog = makeAdminDashboard();
    badBacklog.backlog = {
      unprocessed_buckets: 3,
      oldest_age_seconds: '120',
    };
    const badBuckets = makeAdminDashboard();
    badBuckets.buckets = { PENDING: '3' };

    for (const body of [
      {},
      missingSystem,
      badSystem,
      badVertical,
      badBacklog,
      badBuckets,
    ]) {
      const { api } = makeApi(body);
      await expect(api.admin('session-token')).rejects.toMatchObject({
        kind: 'unexpected_body',
      });
    }
  });
});
