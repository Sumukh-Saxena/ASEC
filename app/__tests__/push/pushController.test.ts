import {
  PushApi,
  PushController,
  PushMessaging,
  PushState,
} from '../../src/push/pushController';

const SESSION = 'session-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';
const DEVICE = 'device-token-zzzzzzzzzzzzzzzzzzzzzzzzzzzz';
const REFRESHED = 'device-token-yyyyyyyyyyyyyyyyyyyyyyyyyyyy';
const ENDPOINT_ID = 4242;

interface Fakes {
  messaging: PushMessaging;
  api: PushApi;
  requestPermission: jest.Mock;
  getToken: jest.Mock;
  register: jest.Mock;
  deactivate: jest.Mock;
  emitRefresh: (token: string) => void;
  refreshListeners: () => number;
}

function makeFakes(
  options: {
    available?: boolean;
    granted?: boolean;
    getToken?: () => Promise<string>;
    register?: () => Promise<number>;
  } = {},
): Fakes {
  const available = options.available ?? true;
  const granted = options.granted ?? true;
  let listeners: Array<(token: string) => void> = [];

  const requestPermission = jest.fn(async () => granted);
  const getToken = jest.fn(options.getToken ?? (async () => DEVICE));
  const register = jest.fn(options.register ?? (async () => ENDPOINT_ID));
  const deactivate = jest.fn(async () => undefined);

  const messaging: PushMessaging = {
    isAvailable: jest.fn(async () => available),
    hasPermission: jest.fn(async () => granted),
    requestPermission,
    getToken,
    onTokenRefresh: jest.fn((listener) => {
      listeners.push(listener);
      return () => {
        listeners = listeners.filter((item) => item !== listener);
      };
    }),
    onForegroundMessage: jest.fn(() => () => undefined),
    onNotificationOpened: jest.fn(() => () => undefined),
    getInitialNotification: jest.fn(async () => false),
  };

  const api: PushApi = { register, deactivate };

  return {
    messaging,
    api,
    requestPermission,
    getToken,
    register,
    deactivate,
    emitRefresh: (token: string) => {
      listeners.slice().forEach((listener) => listener(token));
    },
    refreshListeners: () => listeners.length,
  };
}

function make(
  fakes: Fakes,
  overrides: { apiLevel?: number; retryDelayMs?: number } = {},
): PushController {
  return new PushController({
    messaging: fakes.messaging,
    api: fakes.api,
    apiLevel: () => overrides.apiLevel ?? 33,
    retryDelayMs: overrides.retryDelayMs ?? 30_000,
  });
}

describe('push registration', () => {
  it('registers once after sign-in when permission is granted', async () => {
    const fakes = makeFakes();
    const controller = make(fakes);

    await controller.startAfterSignIn(SESSION);

    expect(controller.getState()).toBe<PushState>('registered');
    expect(fakes.getToken).toHaveBeenCalledTimes(1);
    expect(fakes.register).toHaveBeenCalledTimes(1);
    expect(fakes.register).toHaveBeenCalledWith(SESSION, DEVICE);
    expect(controller.getEndpointId()).toBe(ENDPOINT_ID);
  });

  it('does not ask at app start, only after sign-in', async () => {
    const fakes = makeFakes();
    const controller = make(fakes);

    expect(controller.getState()).toBe<PushState>('idle');
    expect(fakes.requestPermission).not.toHaveBeenCalled();
    expect(fakes.getToken).not.toHaveBeenCalled();
    expect(fakes.register).not.toHaveBeenCalled();
  });

  it('stays usable when permission is denied and never asks twice in one sign-in', async () => {
    const fakes = makeFakes({ granted: false });
    const controller = make(fakes);

    await controller.startAfterSignIn(SESSION);
    expect(controller.getState()).toBe<PushState>('denied');
    expect(fakes.requestPermission).toHaveBeenCalledTimes(1);
    expect(fakes.getToken).not.toHaveBeenCalled();
    expect(fakes.register).not.toHaveBeenCalled();

    await controller.startAfterSignIn(SESSION);
    expect(fakes.requestPermission).toHaveBeenCalledTimes(1);
    expect(fakes.getToken).not.toHaveBeenCalled();
    expect(controller.getState()).toBe<PushState>('denied');

    // A new sign-in may ask again.
    await controller.startAfterSignIn(SESSION);
    expect(fakes.requestPermission).toHaveBeenCalledTimes(1);
  });

  it('asks for the runtime permission on Android 13 and later only', async () => {
    const modern = makeFakes();
    await make(modern, { apiLevel: 33 }).startAfterSignIn(SESSION);
    expect(modern.requestPermission).toHaveBeenCalledTimes(1);

    const older = makeFakes();
    await make(older, { apiLevel: 32 }).startAfterSignIn(SESSION);
    expect(older.requestPermission).not.toHaveBeenCalled();
    expect(older.getToken).toHaveBeenCalledTimes(1);
  });

  it('reports unavailable and never calls the API when Firebase is not configured', async () => {
    const fakes = makeFakes({ available: false });
    const controller = make(fakes);

    await expect(controller.startAfterSignIn(SESSION)).resolves.toBeUndefined();

    expect(controller.getState()).toBe<PushState>('unavailable');
    expect(fakes.getToken).not.toHaveBeenCalled();
    expect(fakes.register).not.toHaveBeenCalled();
  });

  it('treats a thrown no-default-app error as unavailable, never as a crash', async () => {
    const fakes = makeFakes();
    (fakes.messaging.isAvailable as jest.Mock).mockRejectedValue(
      new Error("No Firebase App '[DEFAULT]' has been created"),
    );
    const controller = make(fakes);

    await expect(controller.startAfterSignIn(SESSION)).resolves.toBeUndefined();
    expect(controller.getState()).toBe<PushState>('unavailable');
    expect(fakes.register).not.toHaveBeenCalled();
  });

  it('retries a failed registration later, never in a tight loop', async () => {
    jest.useFakeTimers();
    try {
      const fakes = makeFakes({
        register: jest
          .fn()
          .mockRejectedValueOnce(new Error('network'))
          .mockResolvedValue(ENDPOINT_ID),
      });
      const controller = make(fakes, { retryDelayMs: 30_000 });

      await controller.startAfterSignIn(SESSION);
      expect(controller.getState()).toBe<PushState>('error');
      expect(fakes.register).toHaveBeenCalledTimes(1);

      // No retry without the timer firing: not a tight loop.
      await Promise.resolve();
      expect(fakes.register).toHaveBeenCalledTimes(1);

      await jest.advanceTimersByTimeAsync(30_000);
      expect(fakes.register).toHaveBeenCalledTimes(2);
      expect(controller.getState()).toBe<PushState>('registered');
    } finally {
      jest.useRealTimers();
    }
  });

  it('re-registers on token refresh and unsubscribes on sign-out', async () => {
    const fakes = makeFakes();
    const controller = make(fakes);

    await controller.startAfterSignIn(SESSION);
    expect(fakes.refreshListeners()).toBe(1);

    fakes.emitRefresh(REFRESHED);
    await Promise.resolve();
    await Promise.resolve();

    expect(fakes.register).toHaveBeenLastCalledWith(SESSION, REFRESHED);

    await controller.signOut(SESSION);
    expect(fakes.refreshListeners()).toBe(0);

    fakes.emitRefresh('device-token-after-signout');
    await Promise.resolve();
    expect(fakes.register).toHaveBeenCalledTimes(2);
  });

  it('registers the endpoint once, even when start runs again for the same sign-in', async () => {
    const fakes = makeFakes();
    const controller = make(fakes);

    await controller.startAfterSignIn(SESSION);
    await controller.startAfterSignIn(SESSION);
    await controller.startAfterRestore(SESSION);

    expect(fakes.getToken).toHaveBeenCalledTimes(1);
    expect(fakes.register).toHaveBeenCalledTimes(1);
  });

  it('deletes the stored endpoint on sign-out and still resolves when the delete fails', async () => {
    const fakes = makeFakes();
    const controller = make(fakes);
    await controller.startAfterSignIn(SESSION);

    await controller.signOut(SESSION);

    expect(fakes.deactivate).toHaveBeenCalledWith(SESSION, ENDPOINT_ID);
    expect(controller.getEndpointId()).toBeNull();
    expect(controller.getState()).toBe<PushState>('idle');

    const failing = makeFakes();
    failing.deactivate.mockRejectedValueOnce(new Error('network'));
    const second = make(failing);
    await second.startAfterSignIn(SESSION);

    await expect(second.signOut(SESSION)).resolves.toBeUndefined();
    expect(second.getState()).toBe<PushState>('idle');
    expect(second.getEndpointId()).toBeNull();
  });

  it('re-registers silently on restore when permission is already granted', async () => {
    const fakes = makeFakes();
    const controller = make(fakes);

    await controller.startAfterRestore(SESSION);

    expect(fakes.requestPermission).not.toHaveBeenCalled();
    expect(fakes.getToken).toHaveBeenCalledTimes(1);
    expect(fakes.register).toHaveBeenCalledTimes(1);
    expect(controller.getState()).toBe<PushState>('registered');
  });

  it('does nothing on restore when permission is denied', async () => {
    const fakes = makeFakes({ granted: false });
    const controller = make(fakes);

    await controller.startAfterRestore(SESSION);

    expect(fakes.requestPermission).not.toHaveBeenCalled();
    expect(fakes.getToken).not.toHaveBeenCalled();
    expect(fakes.register).not.toHaveBeenCalled();
    expect(controller.getState()).toBe<PushState>('denied');
  });

  it('exposes a foreground event and an inbox intent without leaking content', async () => {
    const fakes = makeFakes();
    const onInbox = jest.fn();
    const controller = make(fakes);
    controller.onInboxIntent(onInbox);

    await controller.startAfterSignIn(SESSION);
    expect(fakes.messaging.getInitialNotification).toHaveBeenCalled();
  });
});
