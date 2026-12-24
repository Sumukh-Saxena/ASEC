export type PushRouteIntent =
  | { kind: 'task'; taskId: number }
  | {
      kind: 'festivalTask';
      taskId: number;
      mode: 'assignedByMe' | 'assignedToMe';
    }
  | { kind: 'approval'; requestId: number }
  | { kind: 'escalation'; escalationId: number }
  | { kind: 'team' }
  | { kind: 'settings' }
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
  const festivalTaskMatch =
    /^\/festival-tasks\/(assigned-by-me|assigned-to-me)\/([1-9]\d*)$/.exec(
      trimmed,
    );
  if (festivalTaskMatch) {
    const taskId = Number(festivalTaskMatch[2]);
    if (Number.isSafeInteger(taskId) && taskId > 0) {
      return {
        kind: 'festivalTask',
        taskId,
        mode:
          festivalTaskMatch[1] === 'assigned-by-me'
            ? 'assignedByMe'
            : 'assignedToMe',
      };
    }
  }
  const approvalMatch = /^\/approvals\/([1-9]\d*)$/.exec(trimmed);
  if (approvalMatch) {
    const requestId = Number(approvalMatch[1]);
    if (Number.isSafeInteger(requestId) && requestId > 0) return { kind: 'approval', requestId };
  }
  if (/^\/review\/\d+$/.test(trimmed)) {
    return { kind: 'inbox', bannerMessage: REVIEW_NOT_SUPPORTED_MESSAGE };
  }
  const escalationMatch = /^\/coordination\/escalations\/([1-9]\d*)$/.exec(
    trimmed,
  );
  if (escalationMatch) {
    const escalationId = Number(escalationMatch[1]);
    if (Number.isSafeInteger(escalationId)) {
      return { kind: 'escalation', escalationId };
    }
  }
  if (trimmed === '/team') {
    return { kind: 'team' };
  }
  if (trimmed === '/settings') {
    return { kind: 'settings' };
  }
  return { kind: 'inbox' };
}

export type PushNavigateFn = (
  screen:
    | 'TaskDetail'
    | 'FestivalTaskDetail'
    | 'ApprovalDetail'
    | 'EscalationDetail'
    | 'Team'
    | 'Settings'
    | 'Notifications',
  params?: {
    taskId?: number;
    mode?: 'assignedByMe' | 'assignedToMe';
    requestId?: number;
    escalationId?: number;
    bannerMessage?: string;
  },
) => void;

export function dispatchPushIntent(
  intent: PushRouteIntent,
  navigate: PushNavigateFn,
): void {
  if (intent.kind === 'task') {
    navigate('TaskDetail', { taskId: intent.taskId });
    return;
  }
  if (intent.kind === 'festivalTask') {
    navigate('FestivalTaskDetail', {
      taskId: intent.taskId,
      mode: intent.mode,
    });
    return;
  }
  if (intent.kind === 'approval') {
    navigate('ApprovalDetail', { requestId: intent.requestId });
    return;
  }
  if (intent.kind === 'escalation') {
    navigate('EscalationDetail', { escalationId: intent.escalationId });
    return;
  }
  if (intent.kind === 'team') {
    navigate('Team');
    return;
  }
  if (intent.kind === 'settings') {
    navigate('Settings');
    return;
  }
  navigate('Notifications', { bannerMessage: intent.bannerMessage });
}
