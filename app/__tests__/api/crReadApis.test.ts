import { ApiClient } from '../../src/api/client';
import { ENDPOINTS } from '../../src/api/contract';
import { HttpDashboardApi } from '../../src/dashboard/dashboardApi';
import { HttpTeamApi } from '../../src/teamApi';

function clientFor(status: number, body: unknown): ApiClient {
  return new ApiClient({
    baseUrl: 'https://api.example.test',
    fetchImpl: (async () => ({
      status,
      text: async () => JSON.stringify(body),
    })) as unknown as typeof fetch,
  });
}

describe('CR1 responsible-AH selection API', () => {
  it('reads active AH id and name pairs for one vertical', async () => {
    const calls: string[] = [];
    const client = new ApiClient({
      baseUrl: 'https://api.example.test',
      fetchImpl: (async (input: RequestInfo | URL) => {
        calls.push(typeof input === 'string' ? input : input.toString());
        return {
          status: 200,
          text: async () =>
            JSON.stringify({ ahs: [{ person_id: 12, name: 'AH Two' }] }),
        };
      }) as unknown as typeof fetch,
    });

    const response = await new HttpDashboardApi(client).ahs('token', 2);

    expect(response).toEqual({ ahs: [{ person_id: 12, name: 'AH Two' }] });
    expect(calls).toHaveLength(1);
    expect(calls[0].endsWith(ENDPOINTS.verticalAhs.path.replace('{vertical_id}', '2'))).toBe(true);
  });

  it('rejects an AH list with a missing name', async () => {
    const api = new HttpDashboardApi(
      clientFor(200, { ahs: [{ person_id: 12 }] }),
    );

    await expect(api.ahs('token', 2)).rejects.toMatchObject({
      kind: 'unexpected_body',
    });
  });
});

describe('CR3 person current tasks API', () => {
  const body = {
    person_id: 7,
    tasks: [
      {
        id: 22,
        description: 'Prepare the stage',
        status: 'APPROVED',
        vertical: { id: 2, name: 'Decor' },
        task_state: 'IN_PROGRESS',
        assignment_status: 'ACCEPTED',
      },
    ],
  };

  it('reads one person’s tasks without contact fields', async () => {
    const calls: string[] = [];
    const client = new ApiClient({
      baseUrl: 'https://api.example.test',
      fetchImpl: (async (input: RequestInfo | URL) => {
        calls.push(typeof input === 'string' ? input : input.toString());
        return { status: 200, text: async () => JSON.stringify(body) };
      }) as unknown as typeof fetch,
    });

    const response = await new HttpTeamApi(client).tasks('token', 7);

    expect(response).toEqual(body);
    expect(calls[0].endsWith('/team/7/tasks')).toBe(true);
  });

  it('rejects a task without its vertical summary', async () => {
    const api = new HttpTeamApi(
      clientFor(200, {
        person_id: 7,
        tasks: [{ ...body.tasks[0], vertical: undefined }],
      }),
    );

    await expect(api.tasks('token', 7)).rejects.toMatchObject({
      kind: 'unexpected_body',
    });
  });
});
