import { ApiError } from '../../src/api/errors';
import { ConsentApi, SessionApi, SessionController } from '../../src/auth/sessionController';
import { MeResponse, SessionResponse } from '../../src/api/contract';
import { MemorySecureStorage } from '../../src/session/memorySecureStorage';
import { SessionStore } from '../../src/session/sessionStore';

const TOKEN = 'tok_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
const ME: MeResponse = { person: { id: 7, name: 'Test Person', role: 'VOLUNTEER', vertical_ids: [2] } };
const NOTICE = { version: 'v2', text: 'Exact notice text\nSecond line.' };
function makeApi(): SessionApi {
  return {
    requestOtp: jest.fn(async () => undefined),
    verifyOtp: jest.fn(async (): Promise<SessionResponse> => ({ token: TOKEN, expires_at: '2026-12-03T00:00:00Z', person: { id: 7, role: 'VOLUNTEER', vertical_ids: [2] } })),
    me: jest.fn(async () => ME), logout: jest.fn(async () => undefined),
  };
}
function makeConsent(overrides: Partial<ConsentApi> = {}): ConsentApi {
  return {
    status: jest.fn(async () => ({ required_version: 'v2', accepted_version: null, accepted_at: null })),
    notice: jest.fn(async () => NOTICE),
    accept: jest.fn(async (_token, accepted_version) => ({ accepted_version, accepted_at: '2026-01-01T00:00:00Z' })),
    ...overrides,
  };
}

describe('S7 session consent gate', () => {
  it('requires and displays the current server notice after fresh sign-in, then accepts it', async () => {
    const api = makeApi(); const consent = makeConsent();
    const controller = new SessionController({ api, consent, store: new SessionStore(new MemorySecureStorage()) });
    await controller.verifyCode('R1', '123456');
    expect(controller.getState()).toMatchObject({ status: 'consentRequired', notice: NOTICE });
    expect(consent.notice).toHaveBeenCalledTimes(1);
    await controller.acceptConsent();
    expect(consent.accept).toHaveBeenCalledWith(TOKEN, 'v2');
    expect(controller.getState()).toMatchObject({ status: 'signedIn', me: ME.person });
  });

  it('checks restored sessions and does not start push before consent resolves', async () => {
    const api = makeApi(); const consent = makeConsent();
    const push = { startAfterRestore: jest.fn(async () => undefined), startAfterSignIn: jest.fn(async () => undefined), signOut: jest.fn(async () => undefined) };
    const store = new SessionStore(new MemorySecureStorage()); await store.save(TOKEN);
    const controller = new SessionController({ api, consent, store, push });
    await controller.restore();
    expect(controller.getState()).toMatchObject({ status: 'consentRequired', notice: NOTICE });
    expect(push.startAfterRestore).not.toHaveBeenCalled();
    await controller.acceptConsent();
    expect(push.startAfterRestore).toHaveBeenCalledWith(TOKEN);
  });

  it('allows entry when consent is unconfigured or already current', async () => {
    const noConfig = new SessionController({ api: makeApi(), consent: makeConsent({ status: jest.fn(async () => ({ required_version: null, accepted_version: null, accepted_at: null })) }), store: new SessionStore(new MemorySecureStorage()) });
    await noConfig.verifyCode('R1', '123456');
    expect(noConfig.getState().status).toBe('signedIn');
    const current = new SessionController({ api: makeApi(), consent: makeConsent({ status: jest.fn(async () => ({ required_version: 'v2', accepted_version: 'v2', accepted_at: '2026-01-01T00:00:00Z' })) }), store: new SessionStore(new MemorySecureStorage()) });
    await current.verifyCode('R1', '123456');
    expect(current.getState().status).toBe('signedIn');
  });

  it('fails closed on consent errors and supports retry; sign out clears the session', async () => {
    const consent = makeConsent({ status: jest.fn().mockRejectedValueOnce(new ApiError('network')).mockResolvedValue({ required_version: 'v2', accepted_version: null, accepted_at: null }) });
    const api = makeApi(); const store = new SessionStore(new MemorySecureStorage());
    const controller = new SessionController({ api, consent, store });
    await controller.verifyCode('R1', '123456');
    expect(controller.getState()).toEqual({ status: 'consentError' });
    await controller.retryConsent();
    expect(controller.getState()).toMatchObject({ status: 'consentRequired', notice: NOTICE });
    await controller.signOut();
    expect(controller.getState()).toEqual({ status: 'signedOut' });
    await expect(store.load()).resolves.toBeNull();
  });

  it('fails closed when a notice version is stale or acceptance fails', async () => {
    const consent = makeConsent({ notice: jest.fn(async () => ({ version: 'stale', text: NOTICE.text })) });
    const controller = new SessionController({ api: makeApi(), consent, store: new SessionStore(new MemorySecureStorage()) });
    await controller.verifyCode('R1', '123456');
    expect(controller.getState()).toEqual({ status: 'consentError' });
  });

  it('blocks app entry when the acceptance write fails', async () => {
    const consent = makeConsent({ accept: jest.fn(async () => { throw new ApiError('conflict', 409); }) });
    const controller = new SessionController({ api: makeApi(), consent, store: new SessionStore(new MemorySecureStorage()) });
    await controller.verifyCode('R1', '123456');
    expect(controller.getState().status).toBe('consentRequired');
    await controller.acceptConsent();
    expect(controller.getState()).toEqual({ status: 'consentError' });
  });
});
