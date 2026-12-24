import { waitFor } from '@testing-library/react-native';
import {
  dispatchPushIntent,
  parsePushDeepLink,
  PushRouteIntent,
} from '../../src/push/deepLink';
import {
  PushApi,
  PushController,
  PushMessaging,
} from '../../src/push/pushController';

function createFakeMessaging() {
  let fgListener: ((deepLink?: string | null) => void) | null = null;
  let openedListener: ((deepLink?: string | null) => void) | null = null;
  let initialResult: boolean | string | null = false;

  const messaging: PushMessaging = {
    isAvailable: jest.fn(async () => true),
    hasPermission: jest.fn(async () => true),
    requestPermission: jest.fn(async () => true),
    getToken: jest.fn(async () => 'fake-fcm-token'),
    onTokenRefresh: jest.fn(() => () => undefined),
    onForegroundMessage: jest.fn((listener) => {
      fgListener = listener;
      return () => {
        fgListener = null;
      };
    }),
    onNotificationOpened: jest.fn((listener) => {
      openedListener = listener;
      return () => {
        openedListener = null;
      };
    }),
    getInitialNotification: jest.fn(async () => initialResult),
  };

  return {
    messaging,
    triggerForeground: (deepLink?: string | null) => fgListener?.(deepLink),
    triggerOpened: (deepLink?: string | null) => openedListener?.(deepLink),
    setInitial: (val: boolean | string | null) => {
      initialResult = val;
    },
  };
}

function createController(
  messaging: PushMessaging,
  api: PushApi = {
    register: jest.fn(async () => 1),
    deactivate: jest.fn(async () => undefined),
  },
) {
  return new PushController({
    messaging,
    api,
    apiLevel: () => 34,
  });
}

describe('U6 parsePushDeepLink', () => {
  it('routes /tasks/<id> to task detail, /review/<id> to inbox with message, and malformed/unknown to inbox', () => {
    expect(parsePushDeepLink('/tasks/42')).toEqual({ kind: 'task', taskId: 42 });
    expect(parsePushDeepLink('/approvals/42')).toEqual({ kind: 'approval', requestId: 42 });
    expect(parsePushDeepLink('/coordination/escalations/9')).toEqual({
      kind: 'escalation',
      escalationId: 9,
    });
    expect(parsePushDeepLink('/coordination/escalations/0')).toEqual({
      kind: 'inbox',
    });
    expect(parsePushDeepLink('/festival-tasks/assigned-by-me/42')).toEqual({
      kind: 'festivalTask',
      taskId: 42,
      mode: 'assignedByMe',
    });
    expect(parsePushDeepLink('/festival-tasks/assigned-to-me/43')).toEqual({
      kind: 'festivalTask',
      taskId: 43,
      mode: 'assignedToMe',
    });
    expect(parsePushDeepLink('/team')).toEqual({ kind: 'team' });
    expect(parsePushDeepLink('/settings')).toEqual({ kind: 'settings' });
    expect(parsePushDeepLink('/review/7')).toEqual({
      kind: 'inbox',
      bannerMessage: expect.stringMatching(/review is not in this version/i),
    });
    expect(parsePushDeepLink('/tasks/abc')).toEqual({ kind: 'inbox' });
    expect(parsePushDeepLink('/tasks/0')).toEqual({ kind: 'inbox' });
    expect(parsePushDeepLink('/tasks/-5')).toEqual({ kind: 'inbox' });
    expect(parsePushDeepLink('/festival-tasks/assigned-by-me/0')).toEqual({
      kind: 'inbox',
    });
    expect(parsePushDeepLink('/festival-tasks/unknown/42')).toEqual({
      kind: 'inbox',
    });
    expect(parsePushDeepLink('/unknown/1')).toEqual({ kind: 'inbox' });
    expect(parsePushDeepLink('')).toEqual({ kind: 'inbox' });
    expect(parsePushDeepLink(null)).toEqual({ kind: 'inbox' });
    expect(parsePushDeepLink(undefined)).toEqual({ kind: 'inbox' });
    expect(parsePushDeepLink({ bad: true })).toEqual({ kind: 'inbox' });
  });
});

describe('U6 PushController deep-link intents across foreground, background, and closed states', () => {
  it('emits parsed intent on foreground message and background tap for each link kind', async () => {
    const fakes = createFakeMessaging();
    const controller = createController(fakes.messaging);
    const intents: PushRouteIntent[] = [];
    controller.onInboxIntent((intent) => intents.push(intent));

    await controller.startAfterRestore('session-tok');

    // Foreground
    fakes.triggerForeground('/tasks/12');
    fakes.triggerForeground('/review/3');
    fakes.triggerForeground('/tasks/abc');

    // Background tap
    fakes.triggerOpened('/tasks/99');
    fakes.triggerOpened(null);

    expect(intents).toEqual([
      { kind: 'task', taskId: 12 },
      { kind: 'inbox', bannerMessage: 'Review is not in this version.' },
      { kind: 'inbox' },
      { kind: 'task', taskId: 99 },
      { kind: 'inbox' },
    ]);
  });

  it.each([
    ['/tasks/77', { kind: 'task', taskId: 77 }],
    ['/approvals/5', { kind: 'approval', requestId: 5 }],
    [
      '/review/5',
      { kind: 'inbox', bannerMessage: 'Review is not in this version.' },
    ],
    ['/tasks/not-a-number', { kind: 'inbox' }],
    [true, { kind: 'inbox' }],
  ] as const)(
    'emits parsed intent when launched from closed state with %p',
    async (initialValue, expectedIntent) => {
      const fakes = createFakeMessaging();
      fakes.setInitial(initialValue);
      const controller = createController(fakes.messaging);
      const intents: PushRouteIntent[] = [];
      controller.onInboxIntent((intent) => intents.push(intent));

      await controller.startAfterRestore('session-tok');
      await waitFor(() => {
        expect(intents).toEqual([expectedIntent]);
      });
    },
  );
});

describe('U6 dispatchPushIntent', () => {
  it('routes task intent to TaskDetail and inbox intent to Notifications with optional bannerMessage', () => {
    const navigate = jest.fn();

    dispatchPushIntent({ kind: 'task', taskId: 42 }, navigate);
    expect(navigate).toHaveBeenCalledWith('TaskDetail', { taskId: 42 });

    dispatchPushIntent({ kind: 'escalation', escalationId: 9 }, navigate);
    expect(navigate).toHaveBeenCalledWith('EscalationDetail', {
      escalationId: 9,
    });

    dispatchPushIntent(
      { kind: 'festivalTask', taskId: 12, mode: 'assignedToMe' },
      navigate,
    );
    expect(navigate).toHaveBeenCalledWith('FestivalTaskDetail', {
      taskId: 12,
      mode: 'assignedToMe',
    });

    dispatchPushIntent(
      { kind: 'inbox', bannerMessage: 'Review is not in this version.' },
      navigate,
    );
    expect(navigate).toHaveBeenCalledWith('Notifications', {
      bannerMessage: 'Review is not in this version.',
    });

    dispatchPushIntent({ kind: 'inbox' }, navigate);
    expect(navigate).toHaveBeenCalledWith('Notifications', {
      bannerMessage: undefined,
    });
  });
});
