import { ApiClient } from '../../src/api/client';
import { ENDPOINTS, pushEndpointPath } from '../../src/api/contract';
import { HttpPushApi } from '../../src/push/pushApi';

const DEVICE = 'device-token-wwwwwwwwwwwwwwwwwwwwwwwwwwww';
const SESSION = 'tok_dddddddddddddddddddddddddddddddddddddddd';

function clientFor(status: number, body: unknown): ApiClient {
  const text = body === null ? '' : JSON.stringify(body);
  return new ApiClient({
    baseUrl: 'https://api.invalid.example',
    fetchImpl: (async () => ({
      status,
      text: async () => text,
    })) as unknown as typeof fetch,
  });
}

describe('push endpoint contract', () => {
  it('names the OpenAPI paths and operations', () => {
    expect(ENDPOINTS.registerPushEndpoint).toMatchObject({
      method: 'POST',
      path: '/push-endpoints',
      operation: 'register_push_endpoint_push_endpoints_post',
      sessionBearing: false,
    });
    expect(ENDPOINTS.deactivatePushEndpoint).toMatchObject({
      method: 'DELETE',
      path: '/push-endpoints/{endpoint_id}',
      operation: 'deactivate_push_endpoint_push_endpoints__endpoint_id__delete',
      sessionBearing: false,
    });
    expect(pushEndpointPath(4242)).toBe('/push-endpoints/4242');
  });

  it('accepts the observed endpoint handle shape', async () => {
    const api = new HttpPushApi(clientFor(201, { endpoint_id: 7, active: true }));
    await expect(api.register(SESSION, DEVICE)).resolves.toBe(7);
  });

  it('rejects a handle without a numeric endpoint id', async () => {
    const api = new HttpPushApi(clientFor(201, { endpoint_id: '7', active: true }));
    await expect(api.register(SESSION, DEVICE)).rejects.toMatchObject({
      kind: 'unexpected_body',
    });
  });

  it('ignores the active flag on deactivate but requires a numeric id', async () => {
    const ok = new HttpPushApi(
      clientFor(200, { endpoint_id: 7, active: false }),
    );
    await expect(ok.deactivate(SESSION, 7)).resolves.toBeUndefined();

    const bad = new HttpPushApi(clientFor(200, { endpoint_id: null }));
    await expect(bad.deactivate(SESSION, 7)).rejects.toMatchObject({
      kind: 'unexpected_body',
    });
  });

  it('sends only the token and the fixed FCM provider', async () => {
    const calls: Array<{ url: string; body?: string }> = [];
    const client = new ApiClient({
      baseUrl: 'https://api.invalid.example',
      fetchImpl: (async (url: string, init: RequestInit) => {
        calls.push({ url, body: init.body as string | undefined });
        return {
          status: 201,
          text: async () => JSON.stringify({ endpoint_id: 1, active: true }),
        };
      }) as unknown as typeof fetch,
    });
    await new HttpPushApi(client).register(SESSION, DEVICE);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe('https://api.invalid.example/push-endpoints');
    expect(JSON.parse(calls[0].body as string)).toEqual({
      provider: 'FCM',
      token: DEVICE,
    });
  });
});
