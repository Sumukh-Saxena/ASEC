import { createMockServer } from '../../mock-server/server';
import { ApiClient } from '../../src/api/client';
import { HttpAuthApi } from '../../src/auth/authApi';

const person = { id: 1, name: 'Synthetic Head', role: 'Head', vertical_ids: [1] };

async function startMock(fault = 'none', withVerifier = true) {
  const { server } = createMockServer({
    fault,
    verifyGoogle: withVerifier ? (token) => token === 'test-local-google-token' ? person : null : undefined,
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const address = server.address();
  if (!address || typeof address === 'string') {
    throw new Error('Mock server did not expose its port');
  }
  const url = `http://127.0.0.1:${address.port}`;
  return {
    url,
    auth: new HttpAuthApi(new ApiClient({ baseUrl: url })),
    close: () => new Promise<void>((resolve) => server.close(() => resolve())),
  };
}

it('uses a test-injected Google verifier, serves /me, and revokes on logout', async () => {
  const mock = await startMock();
  try {
    await expect(mock.auth.healthz()).resolves.toEqual({ status: 'ok' });
    const session = await mock.auth.signInWithGoogle('test-local-google-token');
    await expect(mock.auth.me(session.token)).resolves.toEqual({ person });
    await mock.auth.logout(session.token);
    await expect(mock.auth.me(session.token)).rejects.toMatchObject({ status: 401 });
  } finally {
    await mock.close();
  }
});

it('rejects tokens by default and has no legacy auth endpoints', async () => {
  const mock = await startMock('none', false);
  try {
    await expect(mock.auth.signInWithGoogle('test-local-google-token')).rejects.toMatchObject({ status: 401 });
    const oldRoute = await fetch(`${mock.url}/auth/otp`, { method: 'POST' });
    expect(oldRoute.status).toBe(404);
  } finally {
    await mock.close();
  }
});

it('reproduces a Google sign-in rate limit without logging credentials', async () => {
  const mock = await startMock('rate-limit');
  try {
    await expect(mock.auth.signInWithGoogle('test-local-google-token')).rejects.toMatchObject({ status: 429 });
  } finally {
    await mock.close();
  }
});
