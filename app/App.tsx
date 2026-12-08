import React, { useEffect, useState, useSyncExternalStore } from 'react';
import { AppState } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { ApiClient } from './src/api/client';
import { HttpAuthApi } from './src/auth/authApi';
import {
  SessionController,
  SessionControllerOptions,
} from './src/auth/sessionController';
import { API_BASE_URL } from './src/config';
import { RootNavigator } from './src/navigation/RootNavigator';
import {
  androidApiLevel,
  firebasePushMessaging,
} from './src/push/firebaseMessaging';
import { HttpPushApi } from './src/push/pushApi';
import { PushController } from './src/push/pushController';
import { KeychainSecureStorage } from './src/session/keychainSecureStorage';
import { SessionStore } from './src/session/sessionStore';

export interface DefaultApp {
  controller: SessionController;
  push: PushController;
}

export function createDefaultApp(): DefaultApp {
  const store = new SessionStore(new KeychainSecureStorage());
  let controller!: SessionController;
  const client = new ApiClient({
    baseUrl: API_BASE_URL,
    onUnauthorized: () => controller.handleUnauthorized(),
  });
  const api = new HttpAuthApi(client);
  const push = new PushController({
    messaging: firebasePushMessaging,
    api: new HttpPushApi(client),
    apiLevel: androidApiLevel,
  });
  const options: SessionControllerOptions = { api, store, push };
  controller = new SessionController(options);
  return { controller, push };
}

export function createDefaultController(): SessionController {
  return createDefaultApp().controller;
}

export interface AppProps {
  controller?: SessionController;
  push?: PushController;
}

export default function App({ controller: provided, push: providedPush }: AppProps = {}) {
  const [app] = useState<{ controller: SessionController; push?: PushController }>(
    () =>
      provided
        ? { controller: provided, push: providedPush }
        : createDefaultApp(),
  );
  const state = useSyncExternalStore(
    app.controller.subscribe,
    app.controller.getState,
    app.controller.getState,
  );

  useEffect(() => {
    app.controller.restore().catch(() => undefined);
  }, [app]);

  useEffect(() => {
    // Foreground is the deferred retry point for a failed registration.
    const subscription = AppState.addEventListener('change', (next) => {
      if (next === 'active') {
        app.push?.onAppForeground().catch(() => undefined);
      }
    });
    return () => subscription.remove();
  }, [app]);

  return (
    <SafeAreaProvider>
      <RootNavigator controller={app.controller} state={state} push={app.push} />
    </SafeAreaProvider>
  );
}
