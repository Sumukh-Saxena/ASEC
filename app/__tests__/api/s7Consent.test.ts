import { ApiClient } from '../../src/api/client';
import { HttpConsentApi } from '../../src/privacy/consentApi';

describe('S7 consent API', () => {
  it('validates status and serves the exact backend notice text', async () => {
    const bodies = [
      { required_version: 'v2', accepted_version: null, accepted_at: null },
      { version: 'v2', text: 'Exact notice text\nSecond line.' },
    ];
    const fetchImpl = jest.fn(async () => ({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(bodies.shift()),
    })) as unknown as typeof fetch;
    const api = new HttpConsentApi(new ApiClient({ baseUrl: 'https://example.test', fetchImpl }));

    await expect(api.status('token')).resolves.toEqual({
      required_version: 'v2', accepted_version: null, accepted_at: null,
    });
    await expect(api.notice()).resolves.toEqual({ version: 'v2', text: 'Exact notice text\nSecond line.' });
    expect(fetchImpl).toHaveBeenNthCalledWith(2, 'https://example.test/privacy-notice', expect.anything());
  });

  it('accepts only the specified notice version using the session token', async () => {
    const fetchImpl = jest.fn(async () => ({
      ok: true,
      status: 201,
      text: async () => JSON.stringify({ accepted_version: 'v2', accepted_at: '2026-01-01T00:00:00Z' }),
    })) as unknown as typeof fetch;
    const api = new HttpConsentApi(new ApiClient({ baseUrl: 'https://example.test', fetchImpl }));

    await expect(api.accept('token', 'v2')).resolves.toMatchObject({ accepted_version: 'v2' });
    expect(fetchImpl).toHaveBeenCalledWith('https://example.test/me/consent', expect.objectContaining({
      method: 'POST', headers: expect.objectContaining({ Authorization: 'Bearer token' }), body: JSON.stringify({ notice_version: 'v2' }),
    }));
  });
});
