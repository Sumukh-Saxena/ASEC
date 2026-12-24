import { ApiClient } from '../../src/api/client';
import { ENDPOINTS, Person } from '../../src/api/contract';
import { HttpDashboardApi } from '../../src/dashboard/dashboardApi';

const MANAGER: Person = {
  id: 2,
  name: 'Head User',
  role: 'Head',
  vertical_ids: [1],
  phone: '+15550100002',
};

function apiFor(body: unknown, status = 200) {
  const fetchImpl = jest.fn(async () => ({
    status,
    text: async () => JSON.stringify(body),
  })) as unknown as typeof fetch;
  return {
    api: new HttpDashboardApi(
      new ApiClient({ baseUrl: 'https://api.example.test', fetchImpl }),
    ),
    fetchImpl,
  };
}

describe('S5 GET /me/manager contract', () => {
  it('uses the session-bearing endpoint and validates per-vertical manager entries', async () => {
    const payload = {
      managers: [{ vertical_id: 1, vertical_name: 'PR', manager: MANAGER }],
    };
    const { api, fetchImpl } = apiFor(payload);
    expect(ENDPOINTS.meManager).toMatchObject({
      method: 'GET',
      path: '/me/manager',
      sessionBearing: true,
    });
    await expect(api.manager('token')).resolves.toEqual(payload);
    expect(fetchImpl).toHaveBeenCalledWith(
      'https://api.example.test/me/manager',
      expect.objectContaining({
        method: 'GET',
        headers: expect.objectContaining({ Authorization: 'Bearer token' }),
      }),
    );
  });

  it('accepts empty managers and null manager entries', async () => {
    const { api: emptyApi } = apiFor({ managers: [] });
    await expect(emptyApi.manager('token')).resolves.toEqual({ managers: [] });

    const payload = {
      managers: [{ vertical_id: 1, vertical_name: 'PR', manager: null }],
    };
    const { api: nullApi } = apiFor(payload);
    await expect(nullApi.manager('token')).resolves.toEqual(payload);
  });

  it('rejects malformed manager bodies', async () => {
    const { api } = apiFor({ managers: [{ vertical_id: 1, manager: { id: 'bad' } }] });
    await expect(api.manager('token')).rejects.toMatchObject({
      kind: 'unexpected_body',
    });
  });
});
