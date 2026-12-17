import { ApiError, ApiErrorKind } from '../api/errors';

/**
 * Every user-visible sign-in message, and the one mapping from a real backend
 * failure to the text the user sees.
 *
 * The table comes from `backend/api/errors.py` and the APP-2 integration run
 * (`npm run test:integration`), not from a guess:
 *
 * | status | code            | ApiError kind | roll-number step          | code step        |
 * |--------|-----------------|---------------|---------------------------|------------------|
 * | 401    | UNAUTHENTICATED | unauthorized  | send failed (unreachable) | Code not accepted |
 * | 403    | FORBIDDEN       | forbidden     | not permitted             | not permitted     |
 * | 404    | NOT_FOUND       | not_found     | app/server disagree       | app/server disagree |
 * | 409    | CONFLICT        | conflict      | conflict, try again       | conflict, try again |
 * | 422    | INVALID_REQUEST | validation    | enter a valid roll number | Code not accepted |
 * | 429    | RATE_LIMITED    | rate_limited  | too many attempts         | too many attempts |
 * | 5xx    | INTERNAL_ERROR  | server        | server could not complete | server could not complete |
 * | -      | -               | network       | check your connection     | check your connection |
 * | -      | -               | timeout       | check your connection     | check your connection |
 *
 * A 401 from a *session* route (`GET /me`, `POST /auth/logout`) is not a screen
 * message: the API client clears the stored session through its single central
 * hook and the app returns to sign-in (see `src/api/client.ts`).
 *
 * The backend sends no `Retry-After` header on its 429 (verified against the
 * running server), so the rate-limit text is fixed and does not invent a
 * countdown. O12-3 fixes the OTP window at 3 requests per 15 minutes.
 */

export const NEUTRAL_CODE_MESSAGE =
  'If this roll number is registered, a code was sent on Discord.';

export const RESEND_NEUTRAL_GUIDANCE =
  'If a code was sent, check Discord. Wait for the timer before requesting another.';

export const NETWORK_MESSAGE =
  'Could not reach the server. Check your connection and try again.';

export const CODE_REJECTED_MESSAGE = 'Code not accepted';

export const RATE_LIMIT_MESSAGE =
  'Too many attempts. Wait a few minutes and try again.';

export const EMPTY_ROLL_MESSAGE = 'Enter your roll number.';

export const INVALID_ROLL_MESSAGE = 'Enter a valid roll number.';

export const SEND_FAILED_MESSAGE = 'Could not send a code. Try again.';

export const SIGN_IN_FAILED_MESSAGE = 'Could not sign in. Try again.';

export const SERVER_MESSAGE =
  'The server could not complete the request. Try again.';

export const FORBIDDEN_MESSAGE = 'You do not have permission to do that.';

export const NOT_FOUND_MESSAGE =
  'The app and the server disagree about this request.';

export const CONFLICT_MESSAGE =
  'The request conflicts with the current state. Try again.';

export const SESSION_EXPIRED_MESSAGE =
  'Your session expired. Please sign in again.';

export const LOADING_MESSAGE = 'Loading...';

export const NO_NOTIFICATIONS_MESSAGE = 'No notifications yet.';

export const FIRST_50_LIMIT_MESSAGE =
  'Showing the first 50. More are not shown in this version.';

export const NO_MY_TASKS_MESSAGE = 'No tasks assigned to you yet.';

export const NO_OPEN_TASKS_MESSAGE = 'No open tasks available right now.';

export const CONFLICT_REFRESHED_MESSAGE =
  'This task changed on the server. Showing the latest state.';

export const STALE_EDIT_MESSAGE =
  'This task changed. Your changes were not saved.';

export const ESCALATION_CONFLICT_MESSAGE =
  'This item changed on the server. Showing the latest state.';

export const ESCALATION_REASON_TOO_LONG =
  'Reason must be 1000 characters or fewer.';

export const ESCALATION_TITLE_REQUIRED = 'Enter an escalation title.';

export const ESCALATION_TITLE_TOO_LONG = 'Title must be 120 characters or fewer.';

export const ESCALATION_DESCRIPTION_TOO_LONG =
  'Description must be 1000 characters or fewer.';

export const DECLINE_REASON_REQUIRED = 'Enter a decline reason.';

export const DECLINE_CONFLICT_MESSAGE =
  'This task changed on the server. Showing the latest state.';

export const DECLINE_HELP_TEXT =
  'Declining cancels this task and asks the FCO to review it.';

export const DISCARD_EDIT_CONFIRM = 'Discard your changes?';

export const REASSIGN_CHOOSE_REMOVE = 'Choose the person to replace.';

export const REASSIGN_CHOOSE_ADD = 'Choose a replacement volunteer.';

export const EMPTY_TASK_DESCRIPTION_MESSAGE = 'Enter a task description.';

export const INVALID_PEOPLE_MESSAGE = 'Enter a whole number of people.';

export const GENERIC_LOAD_ERROR_MESSAGE =
  'Could not load this screen. Try again.';

export function isRetryableApiError(error: unknown): boolean {
  if (error instanceof ApiError) {
    return error.kind !== 'forbidden' && error.kind !== 'unauthorized';
  }
  return true;
}

export function messageForApiError(
  error: unknown,
  fallback = GENERIC_LOAD_ERROR_MESSAGE,
): string {
  if (error instanceof ApiError) {
    if (error.kind === 'unauthorized') {
      return SESSION_EXPIRED_MESSAGE;
    }
    const shared = SHARED[error.kind];
    if (shared) {
      return shared;
    }
  }
  return fallback;
}

/**
 * Shown once, before the Android 13+ notification permission prompt. The
 * inbox is the guaranteed channel, so this text promises nothing push-only.
 */
export const PUSH_EXPLANATION_MESSAGE =
  'Allow notifications so new tasks reach you. You can still see everything inside the app.';

/** The one quiet line on the signed-in screen. */
export function pushStatusLabel(
  state: 'unavailable' | 'idle' | 'asking' | 'denied' | 'registering' | 'registered' | 'error',
): string {
  switch (state) {
    case 'registered':
      return 'Notifications: on';
    case 'unavailable':
      return 'Notifications: unavailable';
    case 'registering':
      return 'Notifications: turning on';
    case 'asking':
    case 'idle':
    case 'denied':
    case 'error':
      return 'Notifications: off';
  }
}

/** Messages that are the same on both sign-in steps. */
const SHARED: Partial<Record<ApiErrorKind, string>> = {
  network: NETWORK_MESSAGE,
  timeout: NETWORK_MESSAGE,
  forbidden: FORBIDDEN_MESSAGE,
  not_found: NOT_FOUND_MESSAGE,
  conflict: CONFLICT_MESSAGE,
  rate_limited: RATE_LIMIT_MESSAGE,
  server: SERVER_MESSAGE,
};

/** The roll-number step: requesting a code. */
export function messageForRequestFailure(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.kind === 'validation') {
      return INVALID_ROLL_MESSAGE;
    }
    const shared = SHARED[error.kind];
    if (shared) {
      return shared;
    }
  }
  return SEND_FAILED_MESSAGE;
}

/** The code step: verifying a code. */
export function messageForVerifyFailure(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.kind === 'unauthorized' || error.kind === 'validation') {
      // A rejected code, an expired code, an exhausted challenge and an unknown
      // roll number are all one 401 on the real backend: one neutral message.
      return CODE_REJECTED_MESSAGE;
    }
    const shared = SHARED[error.kind];
    if (shared) {
      return shared;
    }
  }
  return SIGN_IN_FAILED_MESSAGE;
}
