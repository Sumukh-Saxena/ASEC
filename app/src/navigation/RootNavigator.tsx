import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  NavigationContainer,
  useNavigationContainerRef,
} from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { SessionController, SessionState } from '../auth/sessionController';
import { DashboardApi } from '../dashboard/dashboardApi';
import { NotificationsApi } from '../notifications/notificationsApi';
import { dispatchPushIntent, PushRouteIntent } from '../push/deepLink';
import { PushController } from '../push/pushController';
import { HomeScreen } from '../screens/HomeScreen';
import { AhCreatedTaskDetailScreen } from '../screens/AhCreatedTaskDetailScreen';
import { AhCreatedTasksScreen } from '../screens/AhCreatedTasksScreen';
import { CreateTaskScreen } from '../screens/CreateTaskScreen';
import { LoadingScreen } from '../screens/LoadingScreen';
import { NotificationInboxScreen } from '../screens/NotificationInboxScreen';
import { RestoreErrorScreen } from '../screens/RestoreErrorScreen';
import { SignInFlow } from '../screens/SignInFlow';
import { TaskDetailScreen } from '../screens/TaskDetailScreen';
import { VolunteerTasksScreen } from '../screens/VolunteerTasksScreen';
import { TasksApi } from '../tasks/tasksApi';

export type RootStackParamList = {
  SignIn: undefined;
  Home: undefined;
  Notifications: { bannerMessage?: string } | undefined;
  MyTasks: undefined;
  OpenTasks: undefined;
  TaskDetail: { taskId: number };
  CreatedTasks: undefined;
  CreateTask: undefined;
  CreatedTaskDetail: { taskId: number };
  RestoreError: undefined;
};

const Stack = createNativeStackNavigator<RootStackParamList>();

export interface RootNavigatorProps {
  controller: SessionController;
  state: SessionState;
  /** Optional: only the signed-in screen reads push state. */
  push?: PushController;
  notificationsApi?: NotificationsApi;
  tasksApi?: TasksApi;
  dashboardApi?: DashboardApi;
}

export function RootNavigator({
  controller,
  state,
  push,
  notificationsApi,
  tasksApi,
  dashboardApi,
}: RootNavigatorProps) {
  const [unreadCount, setUnreadCount] = useState(0);
  const navigationRef = useNavigationContainerRef<RootStackParamList>();
  const pendingIntentRef = useRef<PushRouteIntent | null>(null);

  const flushIntent = useCallback(
    (intent: PushRouteIntent) => {
      if (state.status !== 'signedIn' || !navigationRef.isReady()) {
        pendingIntentRef.current = intent;
        return;
      }
      dispatchPushIntent(intent, (screen, params) => {
        if (screen === 'TaskDetail' && tasksApi && params?.taskId) {
          navigationRef.navigate('TaskDetail', { taskId: params.taskId });
        } else if (notificationsApi) {
          navigationRef.navigate('Notifications', {
            bannerMessage: params?.bannerMessage,
          });
        }
      });
    },
    [state.status, navigationRef, tasksApi, notificationsApi],
  );

  useEffect(() => {
    if (!push) {
      return undefined;
    }
    return push.onInboxIntent((intent) => {
      flushIntent(intent);
    });
  }, [push, flushIntent]);

  useEffect(() => {
    if (state.status === 'signedIn' && pendingIntentRef.current) {
      const pending = pendingIntentRef.current;
      pendingIntentRef.current = null;
      flushIntent(pending);
    }
  }, [state.status, flushIntent]);

  useEffect(() => {
    if (state.status !== 'signedIn' || !notificationsApi) {
      setUnreadCount(0);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const token = await controller.getToken();
        if (!token || cancelled) {
          return;
        }
        const res = await notificationsApi.list(token, true);
        if (!cancelled) {
          setUnreadCount(res.notifications.length);
        }
      } catch {
        // Home unread badge is best-effort; inbox shows the full error state.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [state.status, controller, notificationsApi]);

  if (state.status === 'loading') {
    return <LoadingScreen />;
  }

  return (
    <NavigationContainer
      ref={navigationRef}
      onReady={() => {
        if (pendingIntentRef.current) {
          const pending = pendingIntentRef.current;
          pendingIntentRef.current = null;
          flushIntent(pending);
        }
      }}
    >
      <Stack.Navigator screenOptions={{ headerShown: false }}>
        {state.status === 'signedIn' ? (
          <>
            <Stack.Screen name="Home">
              {({ navigation }) => (
                <HomeScreen
                  me={state.me}
                  onSignOut={controller.signOut}
                  push={push}
                  unreadCount={unreadCount}
                  onOpenNotifications={
                    notificationsApi
                      ? () => navigation.navigate('Notifications')
                      : undefined
                  }
                  onOpenMyTasks={
                    dashboardApi
                      ? () => navigation.navigate('MyTasks')
                      : undefined
                  }
                  onOpenOpenTasks={
                    dashboardApi
                      ? () => navigation.navigate('OpenTasks')
                      : undefined
                  }
                  onOpenCreatedTasks={
                    dashboardApi
                      ? () => navigation.navigate('CreatedTasks')
                      : undefined
                  }
                  onOpenCreateTask={
                    dashboardApi && tasksApi
                      ? () => navigation.navigate('CreateTask')
                      : undefined
                  }
                />
              )}
            </Stack.Screen>
            {notificationsApi ? (
              <Stack.Screen
                name="Notifications"
                options={{ headerShown: true, title: 'Notifications' }}
              >
                {({ route }) => (
                  <NotificationInboxScreen
                    api={notificationsApi}
                    getToken={controller.getToken}
                    onUnreadCountChange={setUnreadCount}
                    bannerMessage={route.params?.bannerMessage}
                  />
                )}
              </Stack.Screen>
            ) : null}
            {dashboardApi ? (
              <>
                <Stack.Screen
                  name="MyTasks"
                  options={{ headerShown: true, title: 'My tasks' }}
                >
                  {({ navigation }) => (
                    <VolunteerTasksScreen
                      mode="myTasks"
                      api={dashboardApi}
                      getToken={controller.getToken}
                      onSelectTask={(taskId) =>
                        navigation.navigate('TaskDetail', { taskId })
                      }
                    />
                  )}
                </Stack.Screen>
                <Stack.Screen
                  name="OpenTasks"
                  options={{ headerShown: true, title: 'Open tasks' }}
                >
                  {({ navigation }) => (
                    <VolunteerTasksScreen
                      mode="openTasks"
                      api={dashboardApi}
                      getToken={controller.getToken}
                      onSelectTask={(taskId) =>
                        navigation.navigate('TaskDetail', { taskId })
                      }
                    />
                  )}
                </Stack.Screen>
              </>
            ) : null}
            {tasksApi ? (
              <Stack.Screen
                name="TaskDetail"
                options={{ headerShown: true, title: 'Task' }}
              >
                {({ route, navigation }) => (
                  <TaskDetailScreen
                    taskId={route.params.taskId}
                    api={tasksApi}
                    getToken={controller.getToken}
                    onDone={() => navigation.goBack()}
                  />
                )}
              </Stack.Screen>
            ) : null}
            {dashboardApi && tasksApi ? (
              <>
                <Stack.Screen
                  name="CreatedTasks"
                  options={{ headerShown: true, title: 'Created tasks' }}
                >
                  {({ navigation }) => (
                    <AhCreatedTasksScreen
                      api={dashboardApi}
                      getToken={controller.getToken}
                      onSelectTask={(taskId) =>
                        navigation.navigate('CreatedTaskDetail', { taskId })
                      }
                    />
                  )}
                </Stack.Screen>
                <Stack.Screen
                  name="CreateTask"
                  options={{ headerShown: true, title: 'Create task' }}
                >
                  {({ navigation }) => (
                    <CreateTaskScreen
                      me={state.me}
                      tasksApi={tasksApi}
                      dashboardApi={dashboardApi}
                      getToken={controller.getToken}
                      onCreated={(taskId) =>
                        navigation.replace('CreatedTaskDetail', { taskId })
                      }
                    />
                  )}
                </Stack.Screen>
                <Stack.Screen
                  name="CreatedTaskDetail"
                  options={{ headerShown: true, title: 'Created task' }}
                >
                  {({ route, navigation }) => (
                    <AhCreatedTaskDetailScreen
                      taskId={route.params.taskId}
                      dashboardApi={dashboardApi}
                      tasksApi={tasksApi}
                      getToken={controller.getToken}
                      onCancelled={() => navigation.goBack()}
                    />
                  )}
                </Stack.Screen>
              </>
            ) : null}
          </>
        ) : state.status === 'restoreError' ? (
          <Stack.Screen name="RestoreError">
            {() => (
              <RestoreErrorScreen
                onRetry={controller.restore}
                onSignOut={controller.signOut}
              />
            )}
          </Stack.Screen>
        ) : (
          <Stack.Screen name="SignIn">
            {() => (
              <SignInFlow
                requestCode={controller.requestCode}
                verifyCode={controller.verifyCode}
              />
            )}
          </Stack.Screen>
        )}
      </Stack.Navigator>
    </NavigationContainer>
  );
}
