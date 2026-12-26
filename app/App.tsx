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
import { ANDROID_CONFIG, API_BASE_URL } from './src/config';
import { Button } from './src/components/Button';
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
import { HttpTeamApi, TeamApi } from './src/teamApi';
import { FestivalApi, HttpFestivalApi } from './src/festival/festivalApi';
import {
  CoordinationApi,
  HttpCoordinationApi,
} from './src/coordination/coordinationApi';

export interface DefaultApp {
  controller: SessionController;
  push?: PushController;
  notificationsApi: NotificationsApi;
  tasksApi: TasksApi;
  dashboardApi: DashboardApi;
  teamApi: TeamApi;
  festivalApi: FestivalApi;
  coordinationApi: CoordinationApi;
}

export function createDefaultApp(): DefaultApp {
  const identity = ANDROID_CONFIG.testing ? ANDROID_CONFIG.festivalId : ANDROID_CONFIG.googleWebClientId;
  const store = new SessionStore(new KeychainSecureStorage(), `${API_BASE_URL}|${identity ?? ''}`);
  let controller!: SessionController;
  const client = new ApiClient({
    baseUrl: API_BASE_URL,
    onUnauthorized: (token) => controller.handleUnauthorized(token),
  });
  const api = new HttpAuthApi(client);
  const notificationsApi = new HttpNotificationsApi(client);
  const tasksApi = new HttpTasksApi(client);
  const dashboardApi = new HttpDashboardApi(client);
  const teamApi = new HttpTeamApi(client);
  const festivalApi = new HttpFestivalApi(client);
  const coordinationApi = new HttpCoordinationApi(client);
  const consent = new HttpConsentApi(client);
  const push = ANDROID_CONFIG.testing ? undefined : new PushController({
    messaging: firebasePushMessaging,
    api: new HttpPushApi(client),
    apiLevel: androidApiLevel,
  });
  const options: SessionControllerOptions = {
    api, store, push, consent, allowDevLogin: ANDROID_CONFIG.testing,
  };
  controller = new SessionController(options);
  return {
    controller,
    push,
    notificationsApi,
    tasksApi,
    dashboardApi,
    teamApi,
    festivalApi,
    coordinationApi,
  };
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
  teamApi?: TeamApi;
  festivalApi?: FestivalApi;
  coordinationApi?: CoordinationApi;
}

export default function App({
  controller: provided,
  push: providedPush,
  notificationsApi: providedNotificationsApi,
  tasksApi: providedTasksApi,
  dashboardApi: providedDashboardApi,
  teamApi: providedTeamApi,
  festivalApi: providedFestivalApi,
  coordinationApi: providedCoordinationApi,
}: AppProps = {}) {
  const [app] = useState<{
    controller: SessionController;
    push?: PushController;
    notificationsApi?: NotificationsApi;
    tasksApi?: TasksApi;
    dashboardApi?: DashboardApi;
    teamApi?: TeamApi;
    festivalApi?: FestivalApi;
    coordinationApi?: CoordinationApi;
  }>(() =>
    provided
      ? {
          controller: provided,
          push: providedPush,
          notificationsApi: providedNotificationsApi,
          tasksApi: providedTasksApi,
          dashboardApi: providedDashboardApi,
          teamApi: providedTeamApi,
          festivalApi: providedFestivalApi,
          coordinationApi: providedCoordinationApi,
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
          app.controller.validateCurrentSession().then(() => {
            if (app.controller.getState().status === 'signedIn') {
              return app.push?.onAppForeground();
            }
          }).catch(() => undefined);
        }
      }
    });
    return () => subscription.remove();
  }, [app]);

  return (
    <SafeAreaProvider>
      {__DEV__ && ANDROID_CONFIG.testing && state.status !== 'signedOut' &&
      state.status !== 'loading' ? (
        <Button label="Switch synthetic identity" onPress={app.controller.signOut} />
      ) : null}
      <RootNavigator
        key={__DEV__ && ANDROID_CONFIG.testing
          ? state.status === 'signedIn' ? `sandbox-${state.me.id}` : 'sandbox-signed-out'
          : 'asec'}
        controller={app.controller}
        state={state}
        push={app.push}
        notificationsApi={app.notificationsApi}
        tasksApi={app.tasksApi}
        dashboardApi={app.dashboardApi}
        teamApi={app.teamApi}
        festivalApi={app.festivalApi}
        coordinationApi={app.coordinationApi}
      />
    </SafeAreaProvider>
  );
}
