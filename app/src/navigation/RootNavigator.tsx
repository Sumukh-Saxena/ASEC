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
import { AdminDashboardScreen } from '../screens/AdminDashboardScreen';
import { AhCreatedTasksScreen } from '../screens/AhCreatedTasksScreen';
import { ApprovalDetailScreen } from '../screens/ApprovalDetailScreen';
import { ApprovalsScreen } from '../screens/ApprovalsScreen';
import { CreateFcoTaskScreen } from '../screens/CreateFcoTaskScreen';
import { ConnectDiscordScreen } from '../screens/ConnectDiscordScreen';
import { PhoneOnboardingScreen } from '../screens/PhoneOnboardingScreen';
import { getGoogleIdToken } from '../auth/googleSignIn';
import { CreateTaskScreen } from '../screens/CreateTaskScreen';
import { HeadOverviewScreen } from '../screens/HeadOverviewScreen';
import { LoadingScreen } from '../screens/LoadingScreen';
import { NotificationInboxScreen } from '../screens/NotificationInboxScreen';
import { TeamScreen } from '../screens/TeamScreen';
import { RestoreErrorScreen } from '../screens/RestoreErrorScreen';
import { SignInFlow } from '../screens/SignInFlow';
import { DebugIdentityScreen } from '../screens/DebugIdentityScreen';
import { ANDROID_CONFIG } from '../config';
import { PrivacyConsentScreen } from '../screens/PrivacyConsentScreen';
import { SettingsScreen } from '../screens/SettingsScreen';
import { TaskDetailScreen } from '../screens/TaskDetailScreen';
import { WorkListScreen } from '../screens/WorkListScreen';
import { VolunteerTasksScreen } from '../screens/VolunteerTasksScreen';
import { TasksApi } from '../tasks/tasksApi';
import { TeamApi } from '../teamApi';
import { FestivalApi } from '../festival/festivalApi';
import { CoordinationApi } from '../coordination/coordinationApi';
import { TaskScope, VerticalSummary } from '../api/contract';
import {
  CoordinationScreen,
  CoordinationTaskDetailScreen,
  EscalationDetailScreen,
  EscalationInboxScreen,
} from '../screens/CoordinationScreens';
import {
  AhContactLookupScreen,
  FestivalAnnouncementsScreen,
  FestivalHeadsDirectoryScreen,
  FestivalOverviewScreen,
  FestivalTaskCreateScreen,
  FestivalTaskDetailScreen,
  FestivalTaskListScreen,
} from '../screens/FestivalScreens';

export type RootStackParamList = {
  SignIn: undefined;
  Home: undefined;
  Settings: undefined;
  Notifications: { bannerMessage?: string } | undefined;
  MyTasks: undefined;
  OpenTasks: undefined;
  TaskDetail: { taskId: number; scope?: TaskScope };
  WorkList: { scope: TaskScope };
  WorkCreatedDetail: { taskId: number };
  CreatedTasks: undefined;
  CreateTask: undefined;
  FcoCreateTask: undefined;
  ConnectDiscordOnboarding: undefined;
  ConnectDiscord: undefined;
  CreatedTaskDetail: { taskId: number };
  Approvals: undefined;
  ApprovalDetail: { requestId: number };
  Team: undefined;
  HeadOverview: undefined;
  AdminDashboard: undefined;
  RestoreError: undefined;
  PrivacyConsent: undefined;
  PrivacyConsentError: undefined;
  FestivalOverview: undefined;
  FestivalHeads: { verticalIds?: number[] } | undefined;
  AhContacts: { verticalId?: number } | undefined;
  Announcements: undefined;
  AnnouncementCompose: undefined;
  AnnouncementSent: undefined;
  FestivalTasks: undefined;
  FestivalTaskCreate: undefined;
  FestivalTaskDetail: {
    taskId: number;
    mode: 'assignedByMe' | 'assignedToMe';
  };
  AssignedFestivalTasks: undefined;
  Coordination: undefined;
  CoordinationTaskDetail: { taskId: number };
  Escalations: undefined;
  EscalationDetail: { escalationId: number };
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
  festivalApi?: FestivalApi;
  coordinationApi?: CoordinationApi;
}

export function RootNavigator({
  controller,
  state,
  push,
  notificationsApi,
  tasksApi,
  dashboardApi,
  teamApi,
  festivalApi,
  coordinationApi,
}: RootNavigatorProps) {
  const [unreadCount, setUnreadCount] = useState(0);
  const [approvalCount, setApprovalCount] = useState(0);
  const [escalationCount, setEscalationCount] = useState(0);
  const [sentAnnouncementsVersion, setSentAnnouncementsVersion] = useState(0);
  const [verticals, setVerticals] = useState<VerticalSummary[]>([]);
  const [discordSkipped, setDiscordSkipped] = useState(false);
  const navigationRef = useNavigationContainerRef<RootStackParamList>();
  const pendingIntentRef = useRef<PushRouteIntent | null>(null);
  const signedInRole = state.status === 'signedIn' ? state.me.role : null;
  const canManageAnnouncements =
    signedInRole !== null &&
    ['fc', 'fco'].includes(signedInRole.trim().toLowerCase());
  const isAdmin =
    signedInRole !== null && signedInRole.trim().toLowerCase() === 'admin';

  useEffect(() => {
    if (state.status !== 'signedIn' || !dashboardApi) {
      return undefined;
    }
    let live = true;
    controller
      .getToken()
      .then(async (token) => {
        if (!token) {
          return;
        }
        const result = await dashboardApi.verticals(token);
        if (live) {
          setVerticals(result.verticals);
        }
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [state.status, controller, dashboardApi]);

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
          tasksApi &&
          params?.taskId
        ) {
          navigationRef.navigate('TaskDetail', { taskId: params.taskId });
        } else if (
          screen === 'FestivalTaskDetail' &&
          signedInRole !== null &&
          ['fc', 'fco', 'head'].includes(signedInRole.trim().toLowerCase()) &&
          festivalApi &&
          params?.taskId &&
          params.mode
        ) {
          navigationRef.navigate('FestivalTaskDetail', {
            taskId: params.taskId,
            mode: params.mode,
          });
        } else if (
          screen === 'ApprovalDetail' &&
          signedInRole !== null &&
          (canNavigateLegacyWorkScreens(signedInRole) ||
            signedInRole.trim().toLowerCase() === 'fco') &&
          dashboardApi &&
          params?.requestId
        ) {
          navigationRef.navigate('ApprovalDetail', { requestId: params.requestId });
        } else if (
          screen === 'EscalationDetail' &&
          signedInRole !== null &&
          ['fco', 'head', 'ah'].includes(signedInRole.trim().toLowerCase()) &&
          coordinationApi &&
          params?.escalationId
        ) {
          navigationRef.navigate('EscalationDetail', {
            escalationId: params.escalationId,
          });
        } else if (
          screen === 'Team' &&
          signedInRole !== null &&
          ['head', 'ah'].includes(signedInRole.trim().toLowerCase()) &&
          teamApi
        ) {
          navigationRef.navigate('Team');
        } else if (screen === 'Settings' && dashboardApi) {
          navigationRef.navigate('Settings');
        } else if (notificationsApi) {
          navigationRef.navigate('Notifications', {
            bannerMessage: params?.bannerMessage,
          });
        }
      });
    },
    [
      state.status,
      signedInRole,
      navigationRef,
      tasksApi,
      notificationsApi,
      dashboardApi,
      teamApi,
      coordinationApi,
      festivalApi,
    ],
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
    if (role !== 'ah' && role !== 'head' && role !== 'fco') {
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
        if (role === 'fco') {
          const queue = await dashboardApi.approvals(token);
          if (!cancelled) {
            setApprovalCount(
              queue.approvals.filter((item) => item.decision === null).length,
            );
          }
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

  useEffect(() => {
    if (
      state.status !== 'signedIn' ||
      !coordinationApi ||
      state.me.role.trim().toLowerCase() !== 'fco'
    ) {
      setEscalationCount(0);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const token = await controller.getToken();
        if (!token || cancelled) {
          return;
        }
        const result = await coordinationApi.escalations(token);
        if (!cancelled) {
          setEscalationCount(
            result.escalations.filter((item) => item.status !== 'RESOLVED')
              .length,
          );
        }
      } catch {
        // Home escalation badge is best-effort; the inbox shows its own error.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [state, controller, coordinationApi]);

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
        {state.status === 'signedIn' &&
        !discordSkipped &&
        state.me.discord_linked === false ? (
          <Stack.Screen name="ConnectDiscordOnboarding">
            {() => (
              <ConnectDiscordScreen
                startDiscordLink={controller.startDiscordLink}
                onSkip={() => setDiscordSkipped(true)}
              />
            )}
          </Stack.Screen>
        ) : state.status === 'signedIn' &&
          state.me.role.trim().toLowerCase() === 'volunteer' &&
          !state.me.phone ? (
          <Stack.Screen name="Settings">
            {() => <PhoneOnboardingScreen savePhone={controller.saveMyPhone} />}
          </Stack.Screen>
        ) : state.status === 'signedIn' ? (
          <>
            <Stack.Screen name="Home">
              {({ navigation }) => (
                <HomeScreen
                  me={state.me}
                  onSignOut={controller.signOut}
                  push={push}
                  unreadCount={unreadCount}
                  approvalCount={approvalCount}
                  escalationCount={escalationCount}
                  onOpenNotifications={
                    notificationsApi
                      ? () => navigation.navigate('Notifications')
                      : undefined
                  }
                  onOpenFestivalOverview={festivalApi ? () => navigation.navigate('FestivalOverview') : undefined}
                  onOpenFestivalHeads={festivalApi ? () => navigation.navigate('FestivalHeads') : undefined}
                  onOpenAhContacts={festivalApi ? () => navigation.navigate('AhContacts') : undefined}
                  onOpenAnnouncements={festivalApi ? () => navigation.navigate('Announcements') : undefined}
                  onOpenFestivalTasks={festivalApi ? () => navigation.navigate('FestivalTasks') : undefined}
                  onOpenAssignedFestivalTasks={festivalApi ? () => navigation.navigate('AssignedFestivalTasks') : undefined}
                  onOpenCoordination={coordinationApi ? () => navigation.navigate('Coordination') : undefined}
                  onOpenEscalations={coordinationApi ? () => navigation.navigate('Escalations') : undefined}
                  onOpenTeam={teamApi ? () => navigation.navigate('Team') : undefined}
                  onOpenMyTasks={
                    tasksApi?.delegations
                      ? () => navigation.navigate('WorkList', { scope: 'assigned' })
                      : dashboardApi && canNavigateLegacyWorkScreens(state.me.role)
                      ? () => navigation.navigate('MyTasks')
                      : undefined
                  }
                  onOpenOpenTasks={
                    dashboardApi && canNavigateLegacyWorkScreens(state.me.role)
                      ? () => navigation.navigate('OpenTasks')
                      : undefined
                  }
                  onOpenCreatedTasks={
                    tasksApi?.createdProgress
                      ? () => navigation.navigate('WorkList', { scope: 'created' })
                      : dashboardApi && canNavigateLegacyWorkScreens(state.me.role)
                      ? () => navigation.navigate('CreatedTasks')
                      : undefined
                  }
                  onOpenDelegatedTasks={tasksApi?.delegations ? () => navigation.navigate('WorkList', { scope: 'delegated' }) : undefined}
                  onOpenCreateTask={
                    signedInRole?.trim().toLowerCase() === 'fc' && festivalApi
                      ? () => navigation.navigate('FestivalTaskCreate')
                      : dashboardApi &&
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
                    ['ah', 'head', 'fco'].includes(
                      state.me.role.trim().toLowerCase(),
                    )
                      ? () => navigation.navigate('Approvals')
                      : undefined
                  }
                  onOpenSettings={() => navigation.navigate('Settings')}
                  onOpenConnectDiscord={() => navigation.navigate('ConnectDiscord')}
                  onOpenFcoCreateTask={
                    tasksApi
                      ? () => navigation.navigate('FcoCreateTask')
                      : undefined
                  }
                  onOpenAdminDashboard={
                    dashboardApi && isAdmin
                      ? () => navigation.navigate('AdminDashboard')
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
                    onOpenIntent={(intent) => flushIntent(intent)}
                  />
                )}
              </Stack.Screen>
            ) : null}
            {dashboardApi ? (
              <>
                {teamApi && ['fc', 'fco', 'head', 'ah'].includes(state.me.role.trim().toLowerCase()) ? (
                  <Stack.Screen name="Team" options={{ headerShown: true, title: 'My team' }}>
                    {() => (
                      <TeamScreen
                        api={teamApi}
                        getToken={controller.getToken}
                        role={state.me.role}
                        verticalIds={state.me.vertical_ids}
                        verticals={verticals}
                      />
                    )}
                  </Stack.Screen>
                ) : null}
                <Stack.Screen name="ConnectDiscord">
                  {({ navigation }) => (
                    <ConnectDiscordScreen
                      startDiscordLink={controller.startDiscordLink}
                      onSkip={() => navigation.goBack()}
                    />
                  )}
                </Stack.Screen>
                {tasksApi ? (
                  <Stack.Screen name="FcoCreateTask">
                    {({ navigation }) => (
                      <CreateFcoTaskScreen
                        tasksApi={tasksApi}
                        getToken={controller.getToken}
                        verticals={verticals}
                        onCreated={(taskId) => navigation.replace('WorkCreatedDetail', { taskId })}
                      />
                    )}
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
                      savePhone={controller.saveMyPhone}
                      onRequestLeave={
                        teamApi?.createLeaveRequest
                          ? async (verticalId) => {
                              const token = await controller.getToken();
                              if (!token) throw new Error('Not signed in');
                              await teamApi.createLeaveRequest!(token, verticalId);
                            }
                          : undefined
                      }
                    />
                  )}
                </Stack.Screen>
                {isAdmin ? (
                  <Stack.Screen
                    name="AdminDashboard"
                    options={{ headerShown: true, title: 'Admin dashboard' }}
                  >
                    {() => (
                      <AdminDashboardScreen
                        api={dashboardApi}
                        getToken={controller.getToken}
                      />
                    )}
                  </Stack.Screen>
                ) : null}
                {canNavigateLegacyWorkScreens(state.me.role) ||
                (state.me.role.trim().toLowerCase() === 'fco' &&
                  coordinationApi) ? (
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
                      {({ navigation, route }) => (
                        <ApprovalDetailScreen
                          requestId={route.params.requestId}
                          api={dashboardApi}
                          getToken={controller.getToken}
                          me={state.me}
                          coordinationApi={coordinationApi}
                          onOpenHeadsContacts={
                            state.me.role.trim().toLowerCase() === 'fco'
                              ? (verticalIds) =>
                                  navigation.navigate('FestivalHeads', {
                                    verticalIds,
                                  })
                              : undefined
                          }
                          onDecisionSaved={(changed) => {
                            if (changed) {
                              setApprovalCount((count) => Math.max(0, count - 1));
                            }
                          }}
                        />
                      )}
                    </Stack.Screen>
                  </>
                ) : null}
                {canNavigateLegacyWorkScreens(state.me.role) ? (
                  <>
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
            {festivalApi ? (
              <>
                {['fc', 'fco'].includes(
                  state.me.role.trim().toLowerCase(),
                ) ? (
                  <>
                    <Stack.Screen
                      name="FestivalOverview"
                      options={{
                        headerShown: true,
                        title: 'Festival overview',
                      }}
                    >
                      {() => (
                        <FestivalOverviewScreen
                          api={festivalApi}
                          getToken={controller.getToken}
                        />
                      )}
                    </Stack.Screen>
                    <Stack.Screen
                      name="FestivalHeads"
                      options={{
                        headerShown: true,
                        title: 'Heads directory',
                      }}
                    >
                      {({ navigation, route }) => (
                        <FestivalHeadsDirectoryScreen
                          api={festivalApi}
                          getToken={controller.getToken}
                          verticalIds={route.params?.verticalIds}
                          onSelectVerticalAhContacts={
                            state.me.role.trim().toLowerCase() === 'fco'
                              ? (verticalId) =>
                                  navigation.navigate('AhContacts', {
                                    verticalId,
                                  })
                              : undefined
                          }
                        />
                      )}
                    </Stack.Screen>
                  </>
                ) : null}
                {state.me.role.trim().toLowerCase() === 'fco' ? (
                  <Stack.Screen
                    name="AhContacts"
                    options={{ headerShown: true, title: 'AH contacts' }}
                  >
                    {({ route }) => (
                      <AhContactLookupScreen
                        api={festivalApi}
                        verticals={verticals}
                        getToken={controller.getToken}
                        initialVerticalId={route.params?.verticalId}
                      />
                    )}
                  </Stack.Screen>
                ) : null}
                <Stack.Screen
                  name="Announcements"
                  options={{ headerShown: true, title: 'Announcements' }}
                >
                  {({ navigation }) => (
                    <FestivalAnnouncementsScreen
                      api={festivalApi}
                      mode="feed"
                      verticals={verticals}
                      getToken={controller.getToken}
                      canManage={canManageAnnouncements}
                      onOpenCompose={
                        canManageAnnouncements
                          ? () => navigation.navigate('AnnouncementCompose')
                          : undefined
                      }
                      onOpenSent={
                        canManageAnnouncements
                          ? () => navigation.navigate('AnnouncementSent')
                          : undefined
                      }
                    />
                  )}
                </Stack.Screen>
                {['fc', 'fco'].includes(
                  state.me.role.trim().toLowerCase(),
                ) ? (
                  <>
                    <Stack.Screen
                      name="AnnouncementCompose"
                      options={{
                        headerShown: true,
                        title: 'Compose announcement',
                      }}
                    >
                      {() => (
                        <FestivalAnnouncementsScreen
                          api={festivalApi}
                          mode="compose"
                          verticals={verticals}
                          getToken={controller.getToken}
                          canManage
                          onPublished={() =>
                            setSentAnnouncementsVersion((version) => version + 1)
                          }
                        />
                      )}
                    </Stack.Screen>
                    <Stack.Screen
                      name="AnnouncementSent"
                      options={{
                        headerShown: true,
                        title: 'Sent announcements',
                      }}
                    >
                      {() => (
                        <FestivalAnnouncementsScreen
                          api={festivalApi}
                          mode="sent"
                          verticals={verticals}
                          getToken={controller.getToken}
                          canManage
                          refreshKey={sentAnnouncementsVersion}
                        />
                      )}
                    </Stack.Screen>
                  </>
                ) : null}
                {state.me.role.trim().toLowerCase() === 'fc' ? (
                  <>
                    <Stack.Screen
                      name="FestivalTasks"
                      options={{ headerShown: true, title: 'Festival tasks' }}
                    >
                      {({ navigation }) => (
                        <FestivalTaskListScreen
                          api={festivalApi}
                          mode="assignedByMe"
                          getToken={controller.getToken}
                          onCreate={() =>
                            navigation.navigate('FestivalTaskCreate')
                          }
                          onOpenTask={(taskId) =>
                            navigation.navigate('FestivalTaskDetail', {
                              taskId,
                              mode: 'assignedByMe',
                            })
                          }
                        />
                      )}
                    </Stack.Screen>
                    <Stack.Screen
                      name="FestivalTaskCreate"
                      options={{
                        headerShown: true,
                        title: 'Assign festival task',
                      }}
                    >
                      {({ navigation }) => (
                        <FestivalTaskCreateScreen
                          api={festivalApi}
                          tasksApi={tasksApi}
                          getToken={controller.getToken}
                          onCreated={(taskId) => taskId === undefined
                            ? navigation.goBack()
                            : navigation.replace('WorkCreatedDetail', { taskId })}
                        />
                      )}
                    </Stack.Screen>
                  </>
                ) : null}
                {['head', 'fco'].includes(
                  state.me.role.trim().toLowerCase(),
                ) ? (
                  <Stack.Screen
                    name="AssignedFestivalTasks"
                    options={{ headerShown: true, title: 'Tasks from FC' }}
                  >
                    {({ navigation }) => (
                      <FestivalTaskListScreen
                        api={festivalApi}
                        mode="assignedToMe"
                        getToken={controller.getToken}
                        onOpenTask={(taskId) =>
                          navigation.navigate('FestivalTaskDetail', {
                            taskId,
                            mode: 'assignedToMe',
                          })
                        }
                      />
                    )}
                  </Stack.Screen>
                ) : null}
                {['fc', 'fco', 'head'].includes(
                  state.me.role.trim().toLowerCase(),
                ) ? (
                  <Stack.Screen
                    name="FestivalTaskDetail"
                    options={{ headerShown: true, title: 'Festival task' }}
                  >
                    {({ navigation, route }) => (
                      <FestivalTaskDetailScreen
                        api={festivalApi}
                        mode={route.params.mode}
                        taskId={route.params.taskId}
                        getToken={controller.getToken}
                        onBack={() => navigation.goBack()}
                      />
                    )}
                  </Stack.Screen>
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
                    me={state.me}
                    coordinationApi={coordinationApi}
                    scope={route.params.scope}
                    onDone={() => navigation.goBack()}
                  />
                )}
              </Stack.Screen>
            ) : null}
            {tasksApi && dashboardApi ? (
              <>
                <Stack.Screen name="WorkList" options={({ route }) => ({
                  headerShown: true,
                  title: { assigned: 'Incoming tasks', created: 'Created tasks', delegated: 'Delegated tasks' }[route.params.scope],
                })}>
                  {({ navigation, route }) => (
                    <WorkListScreen
                      api={tasksApi}
                      getToken={controller.getToken}
                      scope={route.params.scope}
                      onSelect={(taskId) => route.params.scope === 'created'
                        ? navigation.navigate('WorkCreatedDetail', { taskId })
                        : navigation.navigate('TaskDetail', { taskId, scope: route.params.scope })}
                    />
                  )}
                </Stack.Screen>
                <Stack.Screen name="WorkCreatedDetail" options={{ headerShown: true, title: 'Task' }}>
                  {({ navigation, route }) => (
                    <AhCreatedTaskDetailScreen
                      taskId={route.params.taskId}
                      dashboardApi={dashboardApi}
                      tasksApi={tasksApi}
                      getToken={controller.getToken}
                      me={state.me}
                      coordinationApi={coordinationApi}
                      createdScope
                      onCancelled={() => navigation.goBack()}
                    />
                  )}
                </Stack.Screen>
              </>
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
                        navigation.replace(tasksApi.createdProgress ? 'WorkCreatedDetail' : 'CreatedTaskDetail', { taskId })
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
                      coordinationApi={coordinationApi}
                      dashboardApi={dashboardApi}
                      tasksApi={tasksApi}
                      getToken={controller.getToken}
                      onCancelled={() => navigation.goBack()}
                    />
                  )}
                </Stack.Screen>
              </>
            ) : null}
            {dashboardApi &&
            coordinationApi &&
            state.me.role.trim().toLowerCase() === 'fco' ? (
              <>
                <Stack.Screen
                  name="Coordination"
                  options={{ headerShown: true, title: 'Coordination' }}
                >
                  {({ navigation }) => (
                    <CoordinationScreen
                      api={coordinationApi}
                      getToken={controller.getToken}
                      onOpenTaskDetail={(taskId) =>
                        navigation.navigate('CoordinationTaskDetail', { taskId })
                      }
                    />
                  )}
                </Stack.Screen>
                <Stack.Screen
                  name="CoordinationTaskDetail"
                  options={{ headerShown: true, title: 'Cross-vertical task' }}
                >
                  {({ navigation, route }) => (
                    <CoordinationTaskDetailScreen
                      api={coordinationApi}
                      taskId={route.params.taskId}
                      getToken={controller.getToken}
                      onBack={() => navigation.goBack()}
                      onOpenEscalation={(escalationId) =>
                        navigation.navigate('EscalationDetail', {
                          escalationId,
                        })
                      }
                    />
                  )}
                </Stack.Screen>
                <Stack.Screen
                  name="Escalations"
                  options={{ headerShown: true, title: 'Escalations' }}
                >
                  {({ navigation }) => (
                    <EscalationInboxScreen
                      api={coordinationApi}
                      getToken={controller.getToken}
                      onOpenEscalation={(escalationId) =>
                        navigation.navigate('EscalationDetail', {
                          escalationId,
                        })
                      }
                    />
                  )}
                </Stack.Screen>
              </>
            ) : null}
            {coordinationApi &&
            ['fco', 'head', 'ah'].includes(
              state.me.role.trim().toLowerCase(),
            ) ? (
              <Stack.Screen
                name="EscalationDetail"
                options={{ headerShown: true, title: 'Escalation' }}
              >
                {({ navigation, route }) => (
                  <EscalationDetailScreen
                    api={coordinationApi}
                    escalationId={route.params.escalationId}
                    getToken={controller.getToken}
                    onBack={() => navigation.goBack()}
                    onOpenApproval={dashboardApi && signedInRole?.trim().toLowerCase() === 'fco'
                      ? (requestId) => navigation.navigate('ApprovalDetail', { requestId }) : undefined}
                    onOpenTaskDetail={
                      state.me.role.trim().toLowerCase() === 'fco'
                        ? (taskId) =>
                            navigation.navigate('CoordinationTaskDetail', {
                              taskId,
                            })
                        : undefined
                    }
                    onOpenHeadsContacts={
                      state.me.role.trim().toLowerCase() === 'fco' && festivalApi
                        ? (verticalIds) =>
                            navigation.navigate('FestivalHeads', { verticalIds })
                        : undefined
                    }
                  />
                )}
              </Stack.Screen>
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
            {() => __DEV__ && ANDROID_CONFIG.testing ? (
              <DebugIdentityScreen
                festivalName={ANDROID_CONFIG.festivalName}
                identities={ANDROID_CONFIG.identities}
                signIn={controller.switchDebugIdentity}
              />
            ) : (
              <SignInFlow
                signInWithGoogle={controller.signInWithGoogle}
                getGoogleIdToken={() => getGoogleIdToken()}
              />
            )}
          </Stack.Screen>
        )}
      </Stack.Navigator>
    </NavigationContainer>
  );
}
