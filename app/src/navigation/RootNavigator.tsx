import React, { useEffect, useState } from 'react';
import { NavigationContainer } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { SessionController, SessionState } from '../auth/sessionController';
import { DashboardApi } from '../dashboard/dashboardApi';
import { NotificationsApi } from '../notifications/notificationsApi';
import { PushController } from '../push/pushController';
import { HomeScreen } from '../screens/HomeScreen';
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
  Notifications: undefined;
  MyTasks: undefined;
  OpenTasks: undefined;
  TaskDetail: { taskId: number };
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
    <NavigationContainer>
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
                />
              )}
            </Stack.Screen>
            {notificationsApi ? (
              <Stack.Screen
                name="Notifications"
                options={{ headerShown: true, title: 'Notifications' }}
              >
                {() => (
                  <NotificationInboxScreen
                    api={notificationsApi}
                    getToken={controller.getToken}
                    onUnreadCountChange={setUnreadCount}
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
