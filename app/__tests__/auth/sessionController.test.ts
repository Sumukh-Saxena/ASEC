import { ApiError } from '../../src/api/errors';
import {
  SessionApi,
  SessionController,
} from '../../src/auth/sessionController';
import { MeResponse, SessionResponse } from '../../src/api/contract';
import { MemorySecureStorage } from '../../src/session/memorySecureStorage';
import { SessionStore } from '../../src/session/sessionStore';

const TOKEN = 'tok_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';

const ME: MeResponse = {
  person: {
    id: 7,
    name: 'Test Person',
    role: 'VOLUNTEER',
    vertical_ids: [2, 5],
  },
};

function makeApi(overrides: Partial<SessionApi> = {}): SessionApi {
  return {
    signInWithGoogle: jest.fn(
      async (): Promise<SessionResponse> => ({
        token: TOKEN,
        expires_at: '2026-12-03T00:00:00Z',
        person: {
          id: 7,
          role: 'WRONG_ROLE_FROM_VERIFY',
          vertical_ids: [99],
        },
      }),
    ),
    me: jest.fn(async () => ME),
    logout: jest.fn(async () => undefined),
    ...overrides,
  };
}

describe('SessionController restore', () => {
  it('starts signed out when no token is stored', async () => {
    const api = makeApi();
    const store = new SessionStore(new MemorySecureStorage());
    const controller = new SessionController({ api, store });

    await controller.restore();

    expect(controller.getState()).toEqual({ status: 'signedOut' });
    expect(api.me).not.toHaveBeenCalled();
  });

  it('restores a signed-in session from GET /me', async () => {
    const api = makeApi();
    const store = new SessionStore(new MemorySecureStorage());
    await store.save(TOKEN);
    const controller = new SessionController({ api, store });

    await controller.restore();

    expect(api.me).toHaveBeenCalledWith(TOKEN);
    expect(controller.getState()).toEqual({
      status: 'signedIn',
      me: ME.person,
    });
    expect(JSON.stringify(controller.getState())).not.toContain(TOKEN);
  });

  it('clears the stored token and signs out on a 401', async () => {
    const api = makeApi({
      me: jest.fn(async () => {
        throw new ApiError('unauthorized', 401);
      }),
    });
    const store = new SessionStore(new MemorySecureStorage());
    await store.save(TOKEN);
    const controller = new SessionController({ api, store });

    await controller.restore();

    expect(controller.getState()).toEqual({ status: 'signedOut' });
    await expect(store.load()).resolves.toBeNull();
  });

  it('shows a retry state on a network error and keeps the token', async () => {
    const api = makeApi({
      me: jest.fn(async () => {
        throw new ApiError('network');
      }),
    });
    const store = new SessionStore(new MemorySecureStorage());
    await store.save(TOKEN);
    const controller = new SessionController({ api, store });

    await controller.restore();

    expect(controller.getState()).toEqual({ status: 'restoreError' });
    await expect(store.load()).resolves.toBe(TOKEN);
  });
});

describe('SessionController sign-in', () => {
  it('revokes the old session before switching to a backend-issued debug session', async () => {
    const nextToken = 'tok_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';
    const previousSession = new MemorySecureStorage();
    const store = new SessionStore(previousSession);
    await store.save(TOKEN);
    const steps: string[] = [];
    const api = makeApi({
      logout: async (token) => {
        expect(token).toBe(TOKEN);
        steps.push('logout');
      },
      devLogin: async (rollNumber, secret) => {
        expect([rollNumber, secret]).toEqual(['fake-FULL-ADMIN', 'synthetic-secret']);
        expect(await store.load()).toBeNull();
        steps.push('devLogin');
        return { token: nextToken, expires_at: '2026-12-03T00:00:00Z', person: ME.person };
      },
      me: async (token) => {
        expect(token).toBe(nextToken);
        steps.push('me');
        return ME;
      },
    });
    const controller = new SessionController({ api, store, allowDevLogin: true });
    await controller.switchDebugIdentity('fake-FULL-ADMIN', 'synthetic-secret');
    expect(steps).toEqual(['logout', 'devLogin', 'me']);
    expect(controller.getState()).toEqual({ status: 'signedIn', me: ME.person });
    await expect(store.load()).resolves.toBe(nextToken);
  });

  it('keeps the development login disabled by default', async () => {
    const devLogin = jest.fn();
    const controller = new SessionController({
      api: makeApi({ devLogin }),
      store: new SessionStore(new MemorySecureStorage()),
    });
    await expect(controller.switchDebugIdentity('fake-user', 'synthetic')).rejects.toThrow();
    expect(devLogin).not.toHaveBeenCalled();
  });

  it('ignores a late 401 sent with the previous identity token', async () => {
    const store = new SessionStore(new MemorySecureStorage());
    const controller = new SessionController({ api: makeApi(), store });
    await controller.signInWithGoogle('firebase-id-token');
    await controller.handleUnauthorized('synthetic-obsolete-session-token');
    await expect(store.load()).resolves.toBe(TOKEN);
    expect(controller.getState().status).toBe('signedIn');
  });
  it('saves the token and reads role and verticals only from GET /me', async () => {
    const api = makeApi();
    const store = new SessionStore(new MemorySecureStorage());
    const controller = new SessionController({ api, store });

    await controller.signInWithGoogle('firebase-id-token');

    expect(api.signInWithGoogle).toHaveBeenCalledWith('firebase-id-token');
    expect(api.me).toHaveBeenCalledWith(TOKEN);
    await expect(store.load()).resolves.toBe(TOKEN);
    expect(controller.getState()).toEqual({
      status: 'signedIn',
      me: ME.person,
    });
  });

  it('does not save a token when Google sign-in is rejected', async () => {
    const api = makeApi({
      signInWithGoogle: jest.fn(async () => {
        throw new ApiError('unauthorized', 401);
      }),
    });
    const store = new SessionStore(new MemorySecureStorage());
    const controller = new SessionController({ api, store });

    await expect(controller.signInWithGoogle('bad-token')).rejects.toMatchObject({
      kind: 'unauthorized',
    });

    await expect(store.load()).resolves.toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });
});

describe('SessionController sign-out and central 401', () => {
  it('calls POST /auth/logout and clears locally even when logout fails', async () => {
    const api = makeApi({
      logout: jest.fn(async () => {
        throw new ApiError('network');
      }),
    });
    const store = new SessionStore(new MemorySecureStorage());
    await store.save(TOKEN);
    const controller = new SessionController({ api, store });

    await controller.signOut();

    expect(api.logout).toHaveBeenCalledWith(TOKEN);
    await expect(store.load()).resolves.toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });

  it('clears the session when the client reports a central 401', async () => {
    const api = makeApi();
    const store = new SessionStore(new MemorySecureStorage());
    await store.save(TOKEN);
    const controller = new SessionController({ api, store });

    await controller.handleUnauthorized();

    await expect(store.load()).resolves.toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });
});
