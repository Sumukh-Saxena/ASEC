import { MeResponse, SessionResponse } from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import {
  PushSession,
  SessionApi,
  SessionController,
} from '../../src/auth/sessionController';
import { MemorySecureStorage } from '../../src/session/memorySecureStorage';
import { SessionStore } from '../../src/session/sessionStore';

const TOKEN = 'tok_cccccccccccccccccccccccccccccccccccccccc';
const ME: MeResponse = {
  person: { id: 7, name: 'Test Person', role: 'AH', vertical_ids: [1] },
};

function makeApi(): SessionApi {
  return {
    signInWithGoogle: jest.fn(
      async (): Promise<SessionResponse> => ({
        token: TOKEN,
        expires_at: '2026-12-03T00:00:00Z',
        person: { id: 7, role: 'AH', vertical_ids: [1] },
      }),
    ),
    me: jest.fn(async () => ME),
    logout: jest.fn(async () => undefined),
  };
}

function makePush(): jest.Mocked<PushSession> {
  return {
    startAfterSignIn: jest.fn(async (_token: string) => undefined),
    startAfterRestore: jest.fn(async (_token: string) => undefined),
    signOut: jest.fn(async (_token: string) => undefined),
  };
}

async function signedIn(
  api: SessionApi,
  push: PushSession,
): Promise<{ controller: SessionController; store: SessionStore }> {
  const store = new SessionStore(new MemorySecureStorage());
  const controller = new SessionController({ api, store, push });
  await controller.signInWithGoogle('firebase-id-token');
  return { controller, store };
}

describe('session lifecycle with push', () => {
  it('starts push only after a successful sign-in', async () => {
    const api = makeApi();
    const push = makePush();
    const store = new SessionStore(new MemorySecureStorage());
    const controller = new SessionController({ api, store, push });

    await controller.restore();
    expect(push.startAfterRestore).not.toHaveBeenCalled();
    expect(push.startAfterSignIn).not.toHaveBeenCalled();

    await controller.signInWithGoogle('firebase-id-token');
    expect(push.startAfterSignIn).toHaveBeenCalledWith(TOKEN);
  });

  it('starts push after a restore that found a live session', async () => {
    const api = makeApi();
    const push = makePush();
    const store = new SessionStore(new MemorySecureStorage());
    await store.save(TOKEN);
    const controller = new SessionController({ api, store, push });

    await controller.restore();

    expect(push.startAfterRestore).toHaveBeenCalledWith(TOKEN);
    expect(controller.getState().status).toBe('signedIn');
  });

  it('deletes the endpoint before clearing the session and always signs out', async () => {
    const api = makeApi();
    const push = makePush();
    const { controller, store } = await signedIn(api, push);

    push.signOut.mockImplementationOnce(async () => {
      // The session must still be present while push cleans up.
      expect(await store.load()).toBe(TOKEN);
    });

    await controller.signOut();

    expect(push.signOut).toHaveBeenCalledWith(TOKEN);
    expect(api.logout).toHaveBeenCalledWith(TOKEN);
    expect(await store.load()).toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });

  it('still signs out when the push delete fails', async () => {
    const api = makeApi();
    const push = makePush();
    push.signOut.mockRejectedValueOnce(new Error('network'));
    const { controller, store } = await signedIn(api, push);

    await expect(controller.signOut()).resolves.toBeUndefined();

    expect(await store.load()).toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });

  it('signs out when the push delete is rejected with 401 without double-handling', async () => {
    const api = makeApi();
    const push = makePush();
    push.signOut.mockRejectedValueOnce(new ApiError('unauthorized', 401));
    const { controller, store } = await signedIn(api, push);

    await controller.signOut();

    expect(await store.load()).toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
    // The logout call ran exactly once; no second central-clear happened.
    expect(api.logout).toHaveBeenCalledTimes(1);
  });

  it('keeps the APP-2 rule: a wrong sign-in code never discards a session', async () => {
    const api = makeApi();
    const push = makePush();
    (api.signInWithGoogle as jest.Mock).mockRejectedValueOnce(
      new ApiError('unauthorized', 401),
    );
    const store = new SessionStore(new MemorySecureStorage());
    await store.save(TOKEN);
    const controller = new SessionController({ api, store, push });

    await expect(controller.signInWithGoogle('bad-token')).rejects.toBeInstanceOf(
      ApiError,
    );

    expect(await store.load()).toBe(TOKEN);
    expect(push.signOut).not.toHaveBeenCalled();
  });

  it('never lets a failing push start block the signed-in state', async () => {
    const api = makeApi();
    const push = makePush();
    push.startAfterSignIn.mockRejectedValueOnce(new Error('boom'));
    const store = new SessionStore(new MemorySecureStorage());
    const controller = new SessionController({ api, store, push });

    await expect(controller.signInWithGoogle('firebase-id-token')).resolves.toBeUndefined();
    expect(controller.getState().status).toBe('signedIn');
  });

  it('deactivates push before clearing on the central 401 hook', async () => {
    const api = makeApi();
    const push = makePush();
    const { controller, store } = await signedIn(api, push);
    push.signOut.mockImplementationOnce(async () => {
      expect(await store.load()).toBe(TOKEN);
    });

    await controller.handleUnauthorized();

    expect(push.signOut).toHaveBeenCalledWith(TOKEN);
    expect(await store.load()).toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });

  it('deactivates push when restore hits a 401', async () => {
    const api = makeApi();
    (api.me as jest.Mock).mockRejectedValueOnce(
      new ApiError('unauthorized', 401),
    );
    const push = makePush();
    const store = new SessionStore(new MemorySecureStorage());
    await store.save(TOKEN);
    const controller = new SessionController({ api, store, push });

    await controller.restore();

    expect(push.signOut).toHaveBeenCalledWith(TOKEN);
    expect(await store.load()).toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });

  it('deactivates push when the post-sign-in GET /me hits a 401', async () => {
    const api = makeApi();
    (api.me as jest.Mock).mockRejectedValueOnce(
      new ApiError('unauthorized', 401),
    );
    const push = makePush();
    const store = new SessionStore(new MemorySecureStorage());
    const controller = new SessionController({ api, store, push });

    await expect(controller.signInWithGoogle('firebase-id-token')).rejects.toBeInstanceOf(
      ApiError,
    );

    expect(push.signOut).toHaveBeenCalledWith(TOKEN);
    expect(await store.load()).toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });

  it('still clears the session when push sign-out fails on a 401', async () => {
    const api = makeApi();
    const push = makePush();
    push.signOut.mockRejectedValueOnce(new Error('network'));
    const { controller, store } = await signedIn(api, push);

    await controller.handleUnauthorized();

    expect(await store.load()).toBeNull();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
  });
});
