export type PushRouteIntent =
  | { kind: 'task'; taskId: number }
  | { kind: 'inbox'; bannerMessage?: string };

const REVIEW_NOT_SUPPORTED_MESSAGE = 'Review is not in this version.';

/**
 * Parse a push `data.deep_link` string safely.
 * Malformed, unknown, or missing links always fall back to the inbox.
 */
export function parsePushDeepLink(raw: unknown): PushRouteIntent {
  if (typeof raw !== 'string') {
    return { kind: 'inbox' };
  }
  const trimmed = raw.trim();
  const taskMatch = /^\/tasks\/([1-9]\d*)$/.exec(trimmed);
  if (taskMatch) {
    const taskId = Number(taskMatch[1]);
    if (Number.isSafeInteger(taskId) && taskId > 0) {
      return { kind: 'task', taskId };
    }
  }
  if (/^\/review\/\d+$/.test(trimmed)) {
    return { kind: 'inbox', bannerMessage: REVIEW_NOT_SUPPORTED_MESSAGE };
  }
  return { kind: 'inbox' };
}

export type PushNavigateFn = (
  screen: 'TaskDetail' | 'Notifications',
  params?: { taskId?: number; bannerMessage?: string },
) => void;

export function dispatchPushIntent(
  intent: PushRouteIntent,
  navigate: PushNavigateFn,
): void {
  if (intent.kind === 'task') {
    navigate('TaskDetail', { taskId: intent.taskId });
    return;
  }
  navigate('Notifications', { bannerMessage: intent.bannerMessage });
}
