import { parsePushDeepLink, PushRouteIntent } from './deepLink';

/**
 * Push registration state machine.
 *
 * The inbox is the guaranteed channel; push is a convenience. Every failure
 * path here ends in a plain state the app can ignore, never in a thrown error,
 * a red screen or a log line. The device token and the endpoint id stay in
 * memory: they are never logged, never put in an error and never placed in
 * navigation state.
 *
 * The Firebase package is behind the `PushMessaging` seam so every test drives
 * the state machine with fakes and imports no native module.
 */

export type PushState =
  | 'unavailable'
  | 'idle'
  | 'asking'
  | 'denied'
  | 'registering'
  | 'registered'
  | 'error';

/** Every Firebase call the app makes, and nothing else. */
export interface PushMessaging {
  /** False when Firebase is not configured or Google services are missing. */
  isAvailable(): Promise<boolean>;
  /** Current permission state without prompting (restore path). */
  hasPermission(): Promise<boolean>;
  /** Android 13+ runtime request; resolves with the user's answer. */
  requestPermission(): Promise<boolean>;
  getToken(): Promise<string>;
  /** Returns an unsubscribe function. */
  onTokenRefresh(listener: (deviceToken: string) => void): () => void;
  onForegroundMessage(listener: (deepLink?: string | null) => void): () => void;
  onNotificationOpened(listener: (deepLink?: string | null) => void): () => void;
  /** True or deep_link string when the app was launched by tapping a notification. */
  getInitialNotification(): Promise<boolean | string | null>;
}

/** The backend calls, taking the session token from the controller. */
export interface PushApi {
  register(sessionToken: string, deviceToken: string): Promise<number>;
  deactivate(sessionToken: string, endpointId: number): Promise<void>;
}

/**
 * Raised by the Firebase seam when the default app does not exist. It is a
 * configuration state, not a failure: the controller reports `unavailable`
 * and never retries.
 */
export class PushUnavailableError extends Error {
  constructor(reason: string) {
    super(reason);
    this.name = 'PushUnavailableError';
  }
}

export interface PushControllerOptions {
  messaging: PushMessaging;
  api: PushApi;
  /** Android API level; injected so the 13+ branch is testable. */
  apiLevel: () => number;
  /** Delay before the one deferred retry, default 30 s. */
  retryDelayMs?: number;
}

const ANDROID_13 = 33;
const DEFAULT_RETRY_DELAY_MS = 30_000;

export class PushController {
  private readonly messaging: PushMessaging;
  private readonly api: PushApi;
  private readonly apiLevel: () => number;
  private readonly retryDelayMs: number;

  private state: PushState = 'idle';
  private endpointId: number | null = null;
  private sessionToken: string | null = null;
  private askedThisSignIn = false;
  private deniedThisSignIn = false;

  private retryHandle: ReturnType<typeof setTimeout> | null = null;
  private unsubscribeRefresh: (() => void) | null = null;
  private readonly unsubscribeEvents: Array<() => void> = [];
  private eventsSubscribed = false;

  private readonly listeners = new Set<() => void>();
  private readonly inboxListeners = new Set<(intent: PushRouteIntent) => void>();

  constructor(options: PushControllerOptions) {
    this.messaging = options.messaging;
    this.api = options.api;
    this.apiLevel = options.apiLevel;
    this.retryDelayMs = options.retryDelayMs ?? DEFAULT_RETRY_DELAY_MS;
  }

  getState = (): PushState => this.state;

  /** The endpoint id is memory-only and never rendered or logged. */
  getEndpointId = (): number | null => this.endpointId;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  /** Inbox / deep-link routing on a foreground message or a tap. */
  onInboxIntent = (listener: (intent: PushRouteIntent) => void): (() => void) => {
    this.inboxListeners.add(listener);
    return () => {
      this.inboxListeners.delete(listener);
    };
  };

  /** After an interactive sign-in: the only place that may prompt. */
  startAfterSignIn = async (sessionToken: string): Promise<void> => {
    if (sessionToken !== this.sessionToken) {
      this.askedThisSignIn = false;
      this.deniedThisSignIn = false;
    }
    this.sessionToken = sessionToken;
    if (this.isAlreadyRegistered(sessionToken)) {
      return;
    }
    await this.run(sessionToken, true);
  };

  /** App reopened while signed in: never prompts, registers silently. */
  startAfterRestore = async (sessionToken: string): Promise<void> => {
    this.sessionToken = sessionToken;
    if (this.isAlreadyRegistered(sessionToken)) {
      return;
    }
    await this.run(sessionToken, false);
  };

  /** Next foreground: the deferred retry point for a failed registration. */
  onAppForeground = async (): Promise<void> => {
    if (this.state !== 'error' || this.sessionToken === null) {
      return;
    }
    this.clearRetry();
    await this.register(this.sessionToken, null);
  };

  /**
   * Sign-out: delete the endpoint first, then clear local state. A failed
   * delete never blocks sign-out and never throws.
   */
  signOut = async (sessionToken: string): Promise<void> => {
    this.clearRetry();
    this.unsubscribeRefresh?.();
    this.unsubscribeRefresh = null;
    this.unsubscribeEvents.forEach((unsubscribe) => unsubscribe());
    this.unsubscribeEvents.length = 0;
    this.eventsSubscribed = false;

    const endpointId = this.endpointId;
    const token = this.sessionToken ?? sessionToken;

    this.endpointId = null;
    this.sessionToken = null;
    this.askedThisSignIn = false;
    this.deniedThisSignIn = false;

    if (endpointId !== null) {
      try {
        await this.api.deactivate(token, endpointId);
      } catch {
        // A failed delete never blocks sign-out (APP-4 rule).
      }
    }

    this.setState('idle');
  };

  private isAlreadyRegistered(sessionToken: string): boolean {
    return this.state === 'registered' && this.sessionToken === sessionToken;
  }

  private async run(
    sessionToken: string,
    allowPrompt: boolean,
  ): Promise<void> {
    let available = false;
    try {
      available = await this.messaging.isAvailable();
    } catch {
      // "No Firebase App '[DEFAULT]'" is a normal configuration state.
      available = false;
    }
    if (!available) {
      this.setState('unavailable');
      return;
    }

    if (allowPrompt) {
      if (this.deniedThisSignIn) {
        this.setState('denied');
        return;
      }
      if (this.apiLevel() >= ANDROID_13 && !this.askedThisSignIn) {
        this.askedThisSignIn = true;
        this.setState('asking');
        let granted = false;
        try {
          granted = await this.messaging.requestPermission();
        } catch {
          granted = false;
        }
        if (!granted) {
          this.deniedThisSignIn = true;
          this.setState('denied');
          return;
        }
      }
    } else {
      let granted = false;
      try {
        granted = await this.messaging.hasPermission();
      } catch {
        granted = false;
      }
      if (!granted) {
        this.deniedThisSignIn = true;
        this.setState('denied');
        return;
      }
    }

    await this.register(sessionToken, null);
  }

  private async register(
    sessionToken: string,
    deviceTokenOverride: string | null,
  ): Promise<void> {
    this.setState('registering');
    let deviceToken: string;
    try {
      deviceToken = deviceTokenOverride ?? (await this.messaging.getToken());
    } catch (error) {
      if (error instanceof PushUnavailableError) {
        this.setState('unavailable');
        return;
      }
      this.setState('error');
      this.scheduleRetry(sessionToken);
      return;
    }

    try {
      const endpointId = await this.api.register(sessionToken, deviceToken);
      this.endpointId = endpointId;
      this.setState('registered');
      this.subscribeRefresh(sessionToken);
      this.subscribeEvents();
    } catch (error) {
      if (error instanceof PushUnavailableError) {
        this.setState('unavailable');
        return;
      }
      this.setState('error');
      this.scheduleRetry(sessionToken);
    }
  }

  private subscribeRefresh(sessionToken: string): void {
    this.unsubscribeRefresh?.();
    this.unsubscribeRefresh = this.messaging.onTokenRefresh((deviceToken) => {
      if (this.sessionToken !== sessionToken) {
        return;
      }
      this.register(sessionToken, deviceToken).catch(() => undefined);
    });
  }

  private subscribeEvents(): void {
    if (this.eventsSubscribed) {
      return;
    }
    this.eventsSubscribed = true;
    try {
      this.unsubscribeEvents.push(
        this.messaging.onForegroundMessage((deepLink) => {
          this.emitInboxIntent(deepLink);
        }),
      );
      this.unsubscribeEvents.push(
        this.messaging.onNotificationOpened((deepLink) => {
          this.emitInboxIntent(deepLink);
        }),
      );
      this.messaging
        .getInitialNotification()
        .then((opened) => {
          if (opened) {
            this.emitInboxIntent(typeof opened === 'string' ? opened : undefined);
          }
        })
        .catch(() => undefined);
    } catch {
      // A missing native listener never breaks the app.
    }
  }

  private emitInboxIntent(deepLink?: unknown): void {
    // Only the parsed route intent crosses this boundary; never log payloads or tokens.
    const intent = parsePushDeepLink(deepLink);
    this.inboxListeners.forEach((listener) => listener(intent));
  }

  private scheduleRetry(sessionToken: string): void {
    if (this.retryHandle !== null) {
      return;
    }
    this.retryHandle = setTimeout(() => {
      this.retryHandle = null;
      if (this.state === 'error' && this.sessionToken === sessionToken) {
        this.register(sessionToken, null).catch(() => undefined);
      }
    }, this.retryDelayMs);
  }

  private clearRetry(): void {
    if (this.retryHandle !== null) {
      clearTimeout(this.retryHandle);
      this.retryHandle = null;
    }
  }

  private setState(next: PushState): void {
    if (this.state === next) {
      return;
    }
    this.state = next;
    this.listeners.forEach((listener) => listener());
  }
}
