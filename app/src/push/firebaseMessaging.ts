import { Platform } from 'react-native';
import { getApp } from '@react-native-firebase/app';
import {
  AuthorizationStatus,
  getMessaging,
} from '@react-native-firebase/messaging';

import {
  PushMessaging,
  PushUnavailableError,
} from './pushController';

/**
 * The only module that imports the Firebase package (v27 modular API).
 *
 * Every entry point is guarded: building the app without `google-services.json`
 * (or on a device without Google Play services) must produce the `unavailable`
 * state, never a crash. Nothing here logs, stores or returns message content.
 *
 * Note: RNFirebase v27 deprecates the token APIs in favour of FID registration.
 * The ASEC backend stores and sends to FCM tokens, so the token API is the
 * correct one here while the FID flag stays off.
 */

function isNoFirebaseApp(error: unknown): boolean {
  const text = error instanceof Error ? error.message : String(error);
  return text.includes('No Firebase App');
}

async function guard<T>(work: () => Promise<T>): Promise<T> {
  try {
    return await work();
  } catch (error) {
    if (isNoFirebaseApp(error)) {
      throw new PushUnavailableError('firebase-not-configured');
    }
    throw error;
  }
}

function granted(status: number): boolean {
  return status === AuthorizationStatus.AUTHORIZED;
}

/** `Platform.Version` is the API level on Android and a string on iOS. */
export function androidApiLevel(): number {
  if (Platform.OS !== 'android') {
    return 0;
  }
  const version = Number(Platform.Version);
  return Number.isFinite(version) ? version : 0;
}

function extractDeepLink(remoteMessage: { data?: Record<string, unknown> } | null | undefined): string | null {
  const raw = remoteMessage?.data?.deep_link;
  return typeof raw === 'string' ? raw : null;
}

export const firebasePushMessaging: PushMessaging = {
  async isAvailable(): Promise<boolean> {
    try {
      // The guarded first call: throws when the default app is missing.
      const app = getApp();
      getMessaging(app);
      return true;
    } catch {
      return false;
    }
  },

  hasPermission(): Promise<boolean> {
    return guard(async () => granted(await getMessaging().hasPermission()));
  },

  requestPermission(): Promise<boolean> {
    return guard(async () => granted(await getMessaging().requestPermission()));
  },

  getToken(): Promise<string> {
    return guard(async () => getMessaging().getToken());
  },

  onTokenRefresh(listener: (deviceToken: string) => void): () => void {
    try {
      return getMessaging().onTokenRefresh((deviceToken) => listener(deviceToken));
    } catch {
      return () => undefined;
    }
  },

  onForegroundMessage(listener: (deepLink?: string | null) => void): () => void {
    try {
      // Only the deep_link string crosses; payload and tokens are never logged or stored.
      return getMessaging().onMessage((msg) => listener(extractDeepLink(msg)));
    } catch {
      return () => undefined;
    }
  },

  onNotificationOpened(listener: (deepLink?: string | null) => void): () => void {
    try {
      return getMessaging().onNotificationOpenedApp((msg) =>
        listener(extractDeepLink(msg)),
      );
    } catch {
      return () => undefined;
    }
  },

  async getInitialNotification(): Promise<boolean | string | null> {
    try {
      const msg = await getMessaging().getInitialNotification();
      if (msg === null) {
        return false;
      }
      return extractDeepLink(msg) ?? true;
    } catch {
      // Not configured is simply "the app was not opened from a notification".
      return false;
    }
  },
};
