import { ApiError, ApiErrorKind } from '../../src/api/errors';
import {
  CODE_REJECTED_MESSAGE,
  CONFLICT_MESSAGE,
  FORBIDDEN_MESSAGE,
  INVALID_ROLL_MESSAGE,
  NETWORK_MESSAGE,
  NOT_FOUND_MESSAGE,
  RATE_LIMIT_MESSAGE,
  SERVER_MESSAGE,
  SEND_FAILED_MESSAGE,
  SIGN_IN_FAILED_MESSAGE,
  messageForRequestFailure,
  messageForVerifyFailure,
} from '../../src/screens/messages';

/**
 * One row per real backend failure, from `backend/api/errors.py` and the APP-2
 * integration run. `request` is the roll-number step, `verify` is the code step.
 * A 401 from a session route is not a screen message: it clears the session and
 * returns to sign-in (covered in `__tests__/api/client.test.ts`).
 */
const TABLE: Array<{
  status?: number;
  code?: string;
  kind: ApiErrorKind;
  request: string;
  verify: string;
}> = [
  {
    status: 401,
    code: 'UNAUTHENTICATED',
    kind: 'unauthorized',
    request: SEND_FAILED_MESSAGE,
    verify: CODE_REJECTED_MESSAGE,
  },
  {
    status: 403,
    code: 'FORBIDDEN',
    kind: 'forbidden',
    request: FORBIDDEN_MESSAGE,
    verify: FORBIDDEN_MESSAGE,
  },
  {
    status: 404,
    code: 'NOT_FOUND',
    kind: 'not_found',
    request: NOT_FOUND_MESSAGE,
    verify: NOT_FOUND_MESSAGE,
  },
  {
    status: 409,
    code: 'CONFLICT',
    kind: 'conflict',
    request: CONFLICT_MESSAGE,
    verify: CONFLICT_MESSAGE,
  },
  {
    status: 422,
    code: 'INVALID_REQUEST',
    kind: 'validation',
    request: INVALID_ROLL_MESSAGE,
    verify: CODE_REJECTED_MESSAGE,
  },
  {
    status: 429,
    code: 'RATE_LIMITED',
    kind: 'rate_limited',
    request: RATE_LIMIT_MESSAGE,
    verify: RATE_LIMIT_MESSAGE,
  },
  {
    status: 500,
    code: 'INTERNAL_ERROR',
    kind: 'server',
    request: SERVER_MESSAGE,
    verify: SERVER_MESSAGE,
  },
  {
    status: 503,
    code: 'INTERNAL_ERROR',
    kind: 'server',
    request: SERVER_MESSAGE,
    verify: SERVER_MESSAGE,
  },
  {
    kind: 'network',
    request: NETWORK_MESSAGE,
    verify: NETWORK_MESSAGE,
  },
  {
    kind: 'timeout',
    request: NETWORK_MESSAGE,
    verify: NETWORK_MESSAGE,
  },
];

describe('error mapping table', () => {
  it.each(TABLE)(
    'maps $kind ($status $code) to a sign-in message',
    ({ status, code, kind, request, verify }) => {
      const error = new ApiError(kind, status, code);

      expect(messageForRequestFailure(error)).toBe(request);
      expect(messageForVerifyFailure(error)).toBe(verify);
    },
  );

  it('falls back to a generic message for an unknown failure', () => {
    expect(messageForRequestFailure(new Error('boom'))).toBe(SEND_FAILED_MESSAGE);
    expect(messageForVerifyFailure('not an error')).toBe(SIGN_IN_FAILED_MESSAGE);
  });

  it('never shows a server message, a request id or an OTP code', () => {
    const error = new ApiError(
      'unauthorized',
      401,
      'UNAUTHENTICATED',
    );
    for (const message of [
      messageForRequestFailure(error),
      messageForVerifyFailure(error),
    ]) {
      expect(message).not.toContain('Authentication is required');
      expect(message).not.toContain('request_id');
      expect(message).not.toMatch(/\d{6}/);
    }
  });

  it('keeps the rate-limit message fixed because the backend sends no Retry-After', () => {
    expect(RATE_LIMIT_MESSAGE).toBe(
      'Too many attempts. Wait a few minutes and try again.',
    );
  });
});
