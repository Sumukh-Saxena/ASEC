import React, { useEffect, useState, useSyncExternalStore } from 'react';
import { AppState } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { ApiClient } from './src/api/client';
import { HttpAuthApi } from './src/auth/authApi';
import { HttpConsentApi } from './src/privacy/consentApi';
import {
  SessionController,
  SessionControllerOptions,
} from './src/auth/sessionController';
import { API_BASE_URL } from './src/config';
import { DashboardApi, HttpDashboardApi } from './src/dashboard/dashboardApi';
import { RootNavigator } from './src/navigation/RootNavigator';
import {
  HttpNotificationsApi,
  NotificationsApi,
} from './src/notifications/notificationsApi';
import { HttpTasksApi, TasksApi } from './src/tasks/tasksApi';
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
  notificationsApi: NotificationsApi;
  tasksApi: TasksApi;
  dashboardApi: DashboardApi;
}

export function createDefaultApp(): DefaultApp {
  const store = new SessionStore(new KeychainSecureStorage());
  let controller!: SessionController;
  const client = new ApiClient({
    baseUrl: API_BASE_URL,
    onUnauthorized: () => controller.handleUnauthorized(),
  });
  const api = new HttpAuthApi(client);
  const notificationsApi = new HttpNotificationsApi(client);
  const tasksApi = new HttpTasksApi(client);
  const dashboardApi = new HttpDashboardApi(client);
  const consent = new HttpConsentApi(client);
  const push = new PushController({
    messaging: firebasePushMessaging,
    api: new HttpPushApi(client),
    apiLevel: androidApiLevel,
  });
  const options: SessionControllerOptions = { api, store, push, consent };
  controller = new SessionController(options);
  return { controller, push, notificationsApi, tasksApi, dashboardApi };
}

export function createDefaultController(): SessionController {
  return createDefaultApp().controller;
}

export interface AppProps {
  controller?: SessionController;
  push?: PushController;
  notificationsApi?: NotificationsApi;
  tasksApi?: TasksApi;
  dashboardApi?: DashboardApi;
}

export default function App({
  controller: provided,
  push: providedPush,
  notificationsApi: providedNotificationsApi,
  tasksApi: providedTasksApi,
  dashboardApi: providedDashboardApi,
}: AppProps = {}) {
  const [app] = useState<{
    controller: SessionController;
    push?: PushController;
    notificationsApi?: NotificationsApi;
    tasksApi?: TasksApi;
    dashboardApi?: DashboardApi;
  }>(() =>
    provided
      ? {
          controller: provided,
          push: providedPush,
          notificationsApi: providedNotificationsApi,
          tasksApi: providedTasksApi,
          dashboardApi: providedDashboardApi,
        }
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
        if (app.controller.getState().status === 'signedIn') {
          app.push?.onAppForeground().catch(() => undefined);
        }
      }
    });
    return () => subscription.remove();
  }, [app]);

  return (
    <SafeAreaProvider>
      <RootNavigator
        controller={app.controller}
        state={state}
        push={app.push}
        notificationsApi={app.notificationsApi}
        tasksApi={app.tasksApi}
        dashboardApi={app.dashboardApi}
      />
    </SafeAreaProvider>
  );
}
