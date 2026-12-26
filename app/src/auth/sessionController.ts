import { MeResponse, Person, SessionResponse } from '../api/contract';
import { ApiError } from '../api/errors';
import { SessionStore } from '../session/sessionStore';
import { ConsentApi } from '../privacy/consentApi';
import { PrivacyNoticeResponse } from '../api/contract';

export type { ConsentApi } from '../privacy/consentApi';

export interface SessionApi {
  signInWithGoogle(idToken: string): Promise<SessionResponse>;
  devLogin?(rollNumber: string, secret: string): Promise<SessionResponse>;
  me(token: string): Promise<MeResponse>;
  logout(token: string): Promise<void>;
  startDiscordLink?(token: string): Promise<{ authorize_url: string }>;
  saveMyPhone?(token: string, phone: string): Promise<{ phone: string }>;
}

/**
 * The push lifecycle the session controller drives. Every method is optional
 * work: a rejection never changes the signed-in state and never blocks
 * sign-out.
 */
export interface PushSession {
  startAfterSignIn(token: string): Promise<void>;
  startAfterRestore(token: string): Promise<void>;
  signOut(token: string): Promise<void>;
}

export type SessionState =
  | { status: 'loading' }
  | { status: 'signedOut' }
  | { status: 'signedIn'; me: Person }
  | { status: 'restoreError' }
  | { status: 'consentRequired'; me: Person; notice: PrivacyNoticeResponse }
  | { status: 'consentError' };

type SessionEntry = 'restore' | 'signIn';

export interface SessionControllerOptions {
  api: SessionApi;
  store: SessionStore;
  /** Push registration runs only after consent is resolved for sign-in or restore. */
  push?: PushSession;
  consent?: ConsentApi;
  allowDevLogin?: boolean;
}

/**
 * Owns the session state and the only place a token is saved or cleared.
 *
 * The token never enters SessionState, navigation params, rendered text or an
 * error message. Role and verticals are taken only from GET /me.
 */
export class SessionController {
  private readonly api: SessionApi;
  private readonly store: SessionStore;
  private readonly push?: PushSession;
  private readonly consent?: ConsentApi;
  private readonly allowDevLogin: boolean;
  private state: SessionState = { status: 'loading' };
  private readonly listeners = new Set<() => void>();
  private restoring = false;
  private changingDebugIdentity = false;
  private invalidating = false;
  private pendingConsent: { token: string; me: Person; entry: SessionEntry } | null = null;

  constructor(options: SessionControllerOptions) {
    this.api = options.api;
    this.store = options.store;
    this.push = options.push;
    this.consent = options.consent;
    this.allowDevLogin = options.allowDevLogin === true;
  }

  getState = (): SessionState => this.state;

  getToken = async (): Promise<string | null> => this.store.load();

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  restore = async (): Promise<void> => {
    if (this.restoring) {
      return;
    }
    this.restoring = true;
    try {
      const token = await this.store.load();
      if (!token) {
        this.setState({ status: 'signedOut' });
        return;
      }

      try {
        const me = await this.api.me(token);
        await this.resolveConsent(token, me.person, 'restore');
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'unauthorized') {
          await this.runPush(() => this.push?.signOut(token));
          await this.clearQuietly();
          this.setState({ status: 'signedOut' });
          return;
        }
        if (this.state.status !== 'consentError') {
          this.setState({ status: 'restoreError' });
        }
      }
    } finally {
      this.restoring = false;
    }
  };

  signInWithGoogle = async (idToken: string): Promise<void> => {
    let session: SessionResponse;
    try {
      session = await this.api.signInWithGoogle(idToken);
    } catch (error) {
      if (error instanceof ApiError && error.kind === 'unauthorized') {
        this.setState({ status: 'signedOut' });
      }
      throw error;
    }

    await this.finishSignIn(session);
  };

  switchDebugIdentity = async (rollNumber: string, secret: string): Promise<void> => {
    if (!this.allowDevLogin || !this.api.devLogin || this.changingDebugIdentity) {
      throw new Error('development login is unavailable');
    }
    this.changingDebugIdentity = true;
    try {
      await this.signOut();
      const session = await this.api.devLogin(rollNumber, secret);
      await this.finishSignIn(session);
    } finally {
      this.changingDebugIdentity = false;
    }
  };

  private async finishSignIn(session: SessionResponse): Promise<void> {
    await this.store.save(session.token);

    try {
      const me = await this.api.me(session.token);
      await this.resolveConsent(session.token, me.person, 'signIn');
    } catch (error) {
      if (error instanceof ApiError && error.kind === 'unauthorized') {
        await this.runPush(() => this.push?.signOut(session.token));
        await this.clearQuietly();
        this.setState({ status: 'signedOut' });
      } else {
        if (this.state.status !== 'consentError') {
          this.setState({ status: 'restoreError' });
        }
      }
      throw error;
    }
  }

  startDiscordLink = async (): Promise<{ authorize_url: string }> => {
    const token = await this.store.load();
    if (!token || !this.api.startDiscordLink) {
      throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
    }
    return this.api.startDiscordLink(token);
  };

  saveMyPhone = async (phone: string): Promise<void> => {
    const token = await this.store.load();
    if (!token || !this.api.saveMyPhone) {
      throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
    }
    const saved = await this.api.saveMyPhone(token, phone);
    if (this.state.status === 'signedIn') {
      this.setState({
        status: 'signedIn',
        me: { ...this.state.me, phone: saved.phone },
      });
    }
  };

  signOut = async (): Promise<void> => {
    let token: string | null = null;
    try {
      token = await this.store.load();
    } catch {
      token = null;
    }

    if (token) {
      // Endpoint deletion runs first; it never blocks local sign-out.
      await this.runPush(() => this.push?.signOut(token));
      try {
        await this.api.logout(token);
      } catch {
        // Local sign-out must succeed even when the server call fails.
      }
    }

    await this.clearQuietly();
    this.pendingConsent = null;
    this.setState({ status: 'signedOut' });
  };

  retryConsent = async (): Promise<void> => {
    const pending = this.pendingConsent;
    if (!pending) {
      await this.signOut();
      return;
    }
    await this.resolveConsent(pending.token, pending.me, pending.entry);
  };

  acceptConsent = async (): Promise<void> => {
    const state = this.state;
    const pending = this.pendingConsent;
    if (state.status !== 'consentRequired' || !pending || !this.consent) {
      return;
    }
    try {
      const accepted = await this.consent.accept(pending.token, state.notice.version);
      if (accepted.accepted_version !== state.notice.version) {
        throw new Error('consent_version_mismatch');
      }
      this.pendingConsent = null;
      this.setState({ status: 'signedIn', me: pending.me });
      await this.startPush(pending.token, pending.entry);
    } catch {
      if (this.state.status !== 'signedOut') {
        this.setState({ status: 'consentError' });
      }
    }
  };

  /** The client's single central 401 hook. */
  handleUnauthorized = async (failedToken?: string): Promise<void> => {
    let token: string | null = null;
    try {
      token = await this.store.load();
    } catch {
      token = null;
    }
    if (this.invalidating || (failedToken !== undefined && token !== failedToken)) {
      return;
    }
    this.invalidating = true;
    try {
      if (token) {
        await this.runPush(() => this.push?.signOut(token));
      }
      if ((await this.store.load()) === token) {
        await this.clearQuietly();
        this.setState({ status: 'signedOut' });
      }
    } finally {
      this.invalidating = false;
    }
  };

  validateCurrentSession = async (): Promise<void> => {
    const token = await this.store.load();
    if (!token) {
      return;
    }
    try {
      await this.api.me(token);
    } catch (error) {
      if (error instanceof ApiError && error.kind === 'unauthorized') {
        await this.handleUnauthorized(token);
      }
    }
  };

  private setState(next: SessionState): void {
    this.state = next;
    this.listeners.forEach((listener) => listener());
  }

  private async resolveConsent(
    token: string,
    me: Person,
    entry: SessionEntry,
  ): Promise<void> {
    if (!this.consent) {
      this.setState({ status: 'signedIn', me });
      await this.startPush(token, entry);
      return;
    }
    this.pendingConsent = { token, me, entry };
    try {
      const status = await this.consent.status(token);
      if (status.required_version === null || status.accepted_version === status.required_version) {
        this.pendingConsent = null;
        this.setState({ status: 'signedIn', me });
        await this.startPush(token, entry);
        return;
      }
      const notice = await this.consent.notice();
      if (notice.version !== status.required_version) {
        throw new Error('consent_notice_version_mismatch');
      }
      this.setState({ status: 'consentRequired', me, notice });
    } catch {
      if (this.state.status !== 'signedOut') {
        this.setState({ status: 'consentError' });
      }
    }
  }

  private async startPush(token: string, entry: SessionEntry): Promise<void> {
    await this.runPush(() =>
      entry === 'restore'
        ? this.push?.startAfterRestore(token)
        : this.push?.startAfterSignIn(token),
    );
  }

  private async clearQuietly(): Promise<void> {
    this.pendingConsent = null;
    try {
      await this.store.clear();
    } catch {
      // An unreadable storage still leaves the UI signed out.
    }
  }

  /** Push work is best-effort and must never change the session outcome. */
  private async runPush(work: () => Promise<void> | undefined): Promise<void> {
    try {
      await work();
    } catch {
      // A push failure never reaches the user or the session state.
    }
  }
}
