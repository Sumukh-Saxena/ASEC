import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  NavigationContainer,
  useNavigationContainerRef,
} from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { SessionController, SessionState } from '../auth/sessionController';
import { canNavigateLegacyWorkScreens } from '../roles/roleConfig';
import { DashboardApi } from '../dashboard/dashboardApi';
import { NotificationsApi } from '../notifications/notificationsApi';
import { dispatchPushIntent, PushRouteIntent } from '../push/deepLink';
import { PushController } from '../push/pushController';
import { HomeScreen } from '../screens/HomeScreen';
import { AhCreatedTaskDetailScreen } from '../screens/AhCreatedTaskDetailScreen';
import { AhCreatedTasksScreen } from '../screens/AhCreatedTasksScreen';
import { ApprovalDetailScreen } from '../screens/ApprovalDetailScreen';
import { ApprovalsScreen } from '../screens/ApprovalsScreen';
import { CreateTaskScreen } from '../screens/CreateTaskScreen';
import { HeadOverviewScreen } from '../screens/HeadOverviewScreen';
import { LoadingScreen } from '../screens/LoadingScreen';
import { NotificationInboxScreen } from '../screens/NotificationInboxScreen';
import { TeamScreen } from '../screens/TeamScreen';
import { RestoreErrorScreen } from '../screens/RestoreErrorScreen';
import { SignInFlow } from '../screens/SignInFlow';
import { PrivacyConsentScreen } from '../screens/PrivacyConsentScreen';
import { SettingsScreen } from '../screens/SettingsScreen';
import { TaskDetailScreen } from '../screens/TaskDetailScreen';
import { VolunteerTasksScreen } from '../screens/VolunteerTasksScreen';
import { TasksApi } from '../tasks/tasksApi';
import { TeamApi } from '../teamApi';

export type RootStackParamList = {
  SignIn: undefined;
  Home: undefined;
  Settings: undefined;
  Notifications: { bannerMessage?: string } | undefined;
  MyTasks: undefined;
  OpenTasks: undefined;
  TaskDetail: { taskId: number };
  CreatedTasks: undefined;
  CreateTask: undefined;
  CreatedTaskDetail: { taskId: number };
  Approvals: undefined;
  ApprovalDetail: { requestId: number };
  Team: undefined;
  HeadOverview: undefined;
  RestoreError: undefined;
  PrivacyConsent: undefined;
  PrivacyConsentError: undefined;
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
  teamApi?: TeamApi;
}

export function RootNavigator({
  controller,
  state,
  push,
  notificationsApi,
  tasksApi,
  dashboardApi,
  teamApi,
}: RootNavigatorProps) {
  const [unreadCount, setUnreadCount] = useState(0);
  const [approvalCount, setApprovalCount] = useState(0);
  const navigationRef = useNavigationContainerRef<RootStackParamList>();
  const pendingIntentRef = useRef<PushRouteIntent | null>(null);
  const signedInRole = state.status === 'signedIn' ? state.me.role : null;

  const flushIntent = useCallback(
    (intent: PushRouteIntent) => {
      if (state.status !== 'signedIn' || !navigationRef.isReady()) {
        pendingIntentRef.current = intent;
        return;
      }
      dispatchPushIntent(intent, (screen, params) => {
        if (
          screen === 'TaskDetail' &&
          signedInRole !== null &&
          canNavigateLegacyWorkScreens(signedInRole) &&
          tasksApi &&
          params?.taskId
        ) {
          navigationRef.navigate('TaskDetail', { taskId: params.taskId });
        } else if (
          screen === 'ApprovalDetail' &&
          signedInRole !== null &&
          canNavigateLegacyWorkScreens(signedInRole) &&
          dashboardApi &&
          params?.requestId
        ) {
          navigationRef.navigate('ApprovalDetail', { requestId: params.requestId });
        } else if (notificationsApi) {
          navigationRef.navigate('Notifications', {
            bannerMessage: params?.bannerMessage,
          });
        }
      });
    },
    [state.status, signedInRole, navigationRef, tasksApi, notificationsApi, dashboardApi],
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

  useEffect(() => {
    if (state.status !== 'signedIn' || !dashboardApi) {
      setApprovalCount(0);
      return;
    }
    const role = state.me.role.trim().toLowerCase();
    if (role !== 'ah' && role !== 'head') {
      setApprovalCount(0);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const token = await controller.getToken();
        if (!token || cancelled) {
          return;
        }
        const response =
          role === 'head'
            ? await dashboardApi.head(token)
            : await dashboardApi.ah(token);
        if (!cancelled) {
          setApprovalCount(response.attention.approvals);
        }
      } catch {
        // The approval list remains the authoritative place to load the queue.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [state, controller, dashboardApi]);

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
                  approvalCount={approvalCount}
                  onOpenNotifications={
                    notificationsApi
                      ? () => navigation.navigate('Notifications')
                      : undefined
                  }
                  onOpenTeam={dashboardApi && ['head', 'ah'].includes(state.me.role.trim().toLowerCase()) ? () => navigation.navigate('Team') : undefined}
                  onOpenMyTasks={
                    dashboardApi && canNavigateLegacyWorkScreens(state.me.role)
                      ? () => navigation.navigate('MyTasks')
                      : undefined
                  }
                  onOpenOpenTasks={
                    dashboardApi && canNavigateLegacyWorkScreens(state.me.role)
                      ? () => navigation.navigate('OpenTasks')
                      : undefined
                  }
                  onOpenCreatedTasks={
                    dashboardApi && canNavigateLegacyWorkScreens(state.me.role)
                      ? () => navigation.navigate('CreatedTasks')
                      : undefined
                  }
                  onOpenCreateTask={
                    dashboardApi &&
                    tasksApi &&
                    canNavigateLegacyWorkScreens(state.me.role)
                      ? () => navigation.navigate('CreateTask')
                      : undefined
                  }
                  onOpenVerticalOverview={
                    dashboardApi && state.me.role.trim().toLowerCase() === 'head'
                      ? () => navigation.navigate('HeadOverview')
                      : undefined
                  }
                  onOpenApprovals={
                    dashboardApi &&
                    ['ah', 'head'].includes(state.me.role.trim().toLowerCase())
                      ? () => navigation.navigate('Approvals')
                      : undefined
                  }
                  onOpenSettings={() => navigation.navigate('Settings')}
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
                    onOpenIntent={(intent) => flushIntent(intent)}
                  />
                )}
              </Stack.Screen>
            ) : null}
            {dashboardApi ? (
              <>
                {teamApi && ['head', 'ah'].includes(state.me.role.trim().toLowerCase()) ? (
                  <Stack.Screen name="Team" options={{ headerShown: true, title: 'My team' }}>
                    {() => <TeamScreen api={teamApi} getToken={controller.getToken} role={state.me.role} />}
                  </Stack.Screen>
                ) : null}
                <Stack.Screen
                  name="Settings"
                  options={{ headerShown: true, title: 'Settings' }}
                >
                  {() => (
                    <SettingsScreen
                      me={state.me}
                      api={dashboardApi}
                      getToken={controller.getToken}
                      push={push}
                      onSignOut={controller.signOut}
                    />
                  )}
                </Stack.Screen>
                {canNavigateLegacyWorkScreens(state.me.role) ? (
                  <>
                    <Stack.Screen
                      name="Approvals"
                      options={{ headerShown: true, title: 'Approvals' }}
                    >
                      {({ navigation }) => (
                        <ApprovalsScreen
                          api={dashboardApi}
                          getToken={controller.getToken}
                          onSelectApproval={(requestId) =>
                            navigation.navigate('ApprovalDetail', { requestId })
                          }
                        />
                      )}
                    </Stack.Screen>
                    <Stack.Screen
                      name="ApprovalDetail"
                      options={{ headerShown: true, title: 'Approval' }}
                    >
                      {({ route }) => (
                        <ApprovalDetailScreen
                          requestId={route.params.requestId}
                          api={dashboardApi}
                          getToken={controller.getToken}
                          onDecisionSaved={(changed) => {
                            if (changed) {
                              setApprovalCount((count) => Math.max(0, count - 1));
                            }
                          }}
                        />
                      )}
                    </Stack.Screen>
                    {state.me.role.trim().toLowerCase() === 'head' ? (
                      <Stack.Screen
                        name="HeadOverview"
                        options={{ headerShown: true, title: 'Vertical overview' }}
                      >
                        {({ navigation }) => (
                          <HeadOverviewScreen
                            api={dashboardApi}
                            getToken={controller.getToken}
                            onSelectTask={(taskId) =>
                              navigation.navigate('CreatedTaskDetail', { taskId })
                            }
                          />
                        )}
                      </Stack.Screen>
                    ) : null}
                  </>
                ) : null}
              </>
            ) : null}
            {dashboardApi && canNavigateLegacyWorkScreens(state.me.role) ? (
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
            {tasksApi && canNavigateLegacyWorkScreens(state.me.role) ? (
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
            {dashboardApi &&
            tasksApi &&
            canNavigateLegacyWorkScreens(state.me.role) ? (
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
                      me={state.me}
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
        ) : state.status === 'consentRequired' ? (
          <Stack.Screen name="PrivacyConsent">
            {() => (
              <PrivacyConsentScreen
                notice={state.notice}
                onAccept={controller.acceptConsent}
                onSignOut={controller.signOut}
              />
            )}
          </Stack.Screen>
        ) : state.status === 'consentError' ? (
          <Stack.Screen name="PrivacyConsentError">
            {() => (
              <PrivacyConsentScreen
                error
                onRetry={controller.retryConsent}
                onSignOut={controller.signOut}
              />
            )}
          </Stack.Screen>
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
