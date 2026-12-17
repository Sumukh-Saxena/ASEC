import recordedFixture from '../fixtures/real-api-shapes.json';
import { ApiClient } from '../../src/api/client';
import {
  ENDPOINTS,
  approvalOverridePath,
  escalationActionPath,
  escalationPath,
  escalationStatusPath,
  festivalTaskCancelPath,
  festivalTaskStatusPath,
  verticalAhContactsPath,
  verticalHeadsPath,
} from '../../src/api/contract';
import { isApprovalDecisionResponse } from '../../src/api/validators';
import { HttpAuthApi } from '../../src/auth/authApi';

/**
 * The committed contract shapes checked against the recorded structure fixture.
 *
 * The fixture was recorded by `scripts/integration.js` from the real backend
 * (`python -m backend serve-api --dev-otp` on a freshly seeded fake database).
 * It carries field names and types only, with synthetic values. The TypeScript
 * interfaces in `src/api/contract.ts` are erased at runtime, so the runtime
 * expression of the committed shapes is the validator set in
 * `src/auth/authApi.ts`; these tests drive that code with the recorded body.
 * A backend field rename or type change makes this file fail, which is the
 * point: the fixture and the app must agree.
 */

interface Fixture {
  responses: Record<
    string,
    { status: number; body: Record<string, unknown> | null }
  >;
}

const fixture: Fixture = recordedFixture;

function clientFor(status: number, body: unknown): ApiClient {
  const text = body === null || body === undefined ? '' : JSON.stringify(body);
  return new ApiClient({
    baseUrl: 'https://api.invalid.example',
    fetchImpl: (async () => ({
      status,
      text: async () => text,
    })) as unknown as typeof fetch,
  });
}

function recorded(name: string): { status: number; body: Record<string, unknown> } {
  const entry = fixture.responses[name];
  if (!entry || entry.body === null) {
    throw new Error(`the fixture has no body for ${name}`);
  }
  return { status: entry.status, body: entry.body };
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

describe('contract endpoints', () => {
  it('matches the exported OpenAPI paths and operations', () => {
    expect(ENDPOINTS.requestOtp).toMatchObject({
      method: 'POST',
      path: '/auth/otp',
      operation: 'request_otp_auth_otp_post',
    });
    expect(ENDPOINTS.verifyOtp).toMatchObject({
      method: 'POST',
      path: '/auth/verify',
      operation: 'verify_otp_auth_verify_post',
    });
    expect(ENDPOINTS.logout).toMatchObject({
      method: 'POST',
      path: '/auth/logout',
      operation: 'logout_auth_logout_post',
    });
    expect(ENDPOINTS.me).toMatchObject({
      method: 'GET',
      path: '/me',
      operation: 'me_me_get',
    });
    expect(ENDPOINTS.meConsent).toMatchObject({ method: 'GET', path: '/me/consent', operation: 'me_consent_me_consent_get' });
    expect(ENDPOINTS.acceptConsent).toMatchObject({ method: 'POST', path: '/me/consent', operation: 'accept_me_consent_me_consent_post' });
    expect(ENDPOINTS.privacyNotice).toMatchObject({ method: 'GET', path: '/privacy-notice', operation: 'get_privacy_notice_privacy_notice_get' });
    expect(ENDPOINTS.healthz).toMatchObject({
      method: 'GET',
      path: '/healthz',
      operation: 'healthz_healthz_get',
    });
    expect(ENDPOINTS.verticalAhs).toMatchObject({
      method: 'GET',
      path: '/verticals/{vertical_id}/ahs',
      operation: 'vertical_ah_list_verticals__vertical_id__ahs_get',
    });
    expect(ENDPOINTS.festivalTaskAssignees).toMatchObject({
      method: 'GET', path: '/festival-tasks/assignees',
      operation: 'festival_task_assignees_festival_tasks_assignees_get',
    });
    expect(ENDPOINTS.festivalTaskCreate.path).toBe('/festival-tasks');
    expect(ENDPOINTS.festivalTasksAssignedByMe.path).toBe(
      '/festival-tasks/assigned-by-me',
    );
    expect(ENDPOINTS.festivalTasksAssignedToMe.path).toBe(
      '/festival-tasks/assigned-to-me',
    );
    expect(ENDPOINTS.festivalTaskStatus.path).toBe(
      '/festival-tasks/{task_id}/status',
    );
    expect(ENDPOINTS.festivalTaskCancel.path).toBe(
      '/festival-tasks/{task_id}/cancel',
    );
    expect(festivalTaskStatusPath(7)).toBe('/festival-tasks/7/status');
    expect(festivalTaskCancelPath(7)).toBe('/festival-tasks/7/cancel');
    expect(ENDPOINTS.coordinationTracking).toMatchObject({
      method: 'GET',
      path: '/coordination/tracking',
      operation: 'coordination_tracking_coordination_tracking_get',
    });
    expect(ENDPOINTS.coordinationNudge).toMatchObject({
      method: 'POST',
      path: '/coordination/nudges',
      operation: 'send_coordination_nudge_coordination_nudges_post',
    });
    expect(ENDPOINTS.escalationRaise).toMatchObject({
      method: 'POST',
      path: '/coordination/escalations',
      operation: 'raise_coordination_escalation_coordination_escalations_post',
      sessionBearing: true,
    });
    expect(ENDPOINTS.escalationList).toMatchObject({
      method: 'GET',
      path: '/coordination/escalations',
      operation: 'list_coordination_escalations_coordination_escalations_get',
    });
    expect(ENDPOINTS.escalationRead.path).toBe(
      '/coordination/escalations/{escalation_id}',
    );
    expect(ENDPOINTS.escalationStatus.path).toBe(
      '/coordination/escalations/{escalation_id}/status',
    );
    expect(ENDPOINTS.escalationAction.path).toBe(
      '/coordination/escalations/{escalation_id}/actions',
    );
    expect(escalationPath(9)).toBe('/coordination/escalations/9');
    expect(escalationStatusPath(9)).toBe(
      '/coordination/escalations/9/status',
    );
    expect(escalationActionPath(9)).toBe(
      '/coordination/escalations/9/actions',
    );
    expect(ENDPOINTS.festivalAnnouncementPublish.path).toBe(
      '/festival-announcements',
    );
    expect(ENDPOINTS.festivalAnnouncementFeed.path).toBe(
      '/festival-announcements/feed',
    );
    expect(ENDPOINTS.festivalAnnouncementSent.path).toBe(
      '/festival-announcements/sent',
    );
    expect(ENDPOINTS.teamPersonTasks).toMatchObject({
      method: 'GET',
      path: '/team/{person_id}/tasks',
      operation: 'team_person_tasks_team__person_id__tasks_get',
    });
    expect(ENDPOINTS.approvalOverride).toMatchObject({
      method: 'POST',
      path: '/approvals/{request_id}/override',
      operation: 'override_approval_approvals__request_id__override_post',
      sessionBearing: true,
    });
    expect(approvalOverridePath(12)).toBe('/approvals/12/override');
  });

  it('validates the shared approval decision response used by override', () => {
    const body = {
      request_id: 1,
      task_id: 2,
      decision: 'APPROVED',
      message: null,
      decided_by: 3,
      decided_at: '2026-11-13T09:00:00+00:00',
      changed: true,
      notified: 1,
    };
    expect(isApprovalDecisionResponse(body)).toBe(true);
    expect(isApprovalDecisionResponse({ ...body, notified: '1' })).toBe(false);
  });

  it('marks exactly the token-bearing endpoints as session-bearing', () => {
    expect(ENDPOINTS.requestOtp.sessionBearing).toBe(false);
    expect(ENDPOINTS.verifyOtp.sessionBearing).toBe(false);
    expect(ENDPOINTS.healthz.sessionBearing).toBe(false);
    expect(ENDPOINTS.me.sessionBearing).toBe(true);
    expect(ENDPOINTS.logout.sessionBearing).toBe(true);
    expect(ENDPOINTS.meConsent.sessionBearing).toBe(true);
    expect(ENDPOINTS.acceptConsent.sessionBearing).toBe(true);
    expect(ENDPOINTS.privacyNotice.sessionBearing).toBe(false);
    expect(ENDPOINTS.verticalAhs.sessionBearing).toBe(true);
    expect(ENDPOINTS.verticalHeads).toMatchObject({
      method: 'GET',
      path: '/verticals/{vertical_id}/heads',
      operation: 'vertical_head_list_verticals__vertical_id__heads_get',
      sessionBearing: true,
    });
    expect(verticalHeadsPath(2)).toBe('/verticals/2/heads');
    expect(ENDPOINTS.festivalOverview).toMatchObject({
      method: 'GET',
      path: '/festival/overview',
      operation: 'festival_overview_festival_overview_get',
    });
    expect(ENDPOINTS.festivalHeads).toMatchObject({
      method: 'GET',
      path: '/festival/heads',
      operation: 'festival_heads_directory_festival_heads_get',
    });
    expect(ENDPOINTS.verticalAhContacts).toMatchObject({
      method: 'GET',
      path: '/verticals/{vertical_id}/ah-contacts',
      operation: 'fco_ah_contacts_verticals__vertical_id__ah_contacts_get',
    });
    expect(verticalAhContactsPath(8)).toBe('/verticals/8/ah-contacts');
    expect(ENDPOINTS.teamPersonTasks.sessionBearing).toBe(true);
  });
});

describe('recorded structure fixture', () => {
  it('records the status codes the app relies on', () => {
    expect(fixture.responses['GET /healthz'].status).toBe(200);
    expect(fixture.responses['POST /auth/otp'].status).toBe(202);
    expect(fixture.responses['POST /auth/verify'].status).toBe(200);
    expect(fixture.responses['POST /auth/logout'].status).toBe(204);
    expect(fixture.responses['GET /me'].status).toBe(200);
    expect(fixture.responses.error.status).toBe(401);
  });

  it('has no body for the 204 logout', () => {
    expect(fixture.responses['POST /auth/logout'].body).toBeNull();
  });

  it('accepts the recorded GET /healthz body', async () => {
    const { status, body } = recorded('GET /healthz');
    await expect(
      new HttpAuthApi(clientFor(status, body)).healthz(),
    ).resolves.toEqual(body);
  });

  it('accepts the recorded POST /auth/otp body', async () => {
    const { status, body } = recorded('POST /auth/otp');
    await expect(
      new HttpAuthApi(clientFor(status, body)).requestOtp('R1'),
    ).resolves.toBeUndefined();
  });

  it('rejects an OTP body whose status is not accepted', async () => {
    const { status, body } = recorded('POST /auth/otp');
    await expect(
      new HttpAuthApi(clientFor(status, { ...body, status: 'queued' })).requestOtp(
        'R1',
      ),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
  });

  it('accepts the recorded POST /auth/verify body', async () => {
    const { status, body } = recorded('POST /auth/verify');
    const session = await new HttpAuthApi(
      clientFor(status, body),
    ).verifyOtp('R1', '123456');
    expect(session.token).toEqual(expect.any(String));
    expect(session.expires_at).toEqual(expect.any(String));
    expect(session.person).toMatchObject({
      id: expect.any(Number),
      role: expect.any(String),
      vertical_ids: expect.any(Array),
    });
  });

  it.each(['token', 'expires_at', 'person'])(
    'rejects a verify body missing %s',
    async (key) => {
      const { status, body } = recorded('POST /auth/verify');
      const mutated = clone(body);
      delete mutated[key];
      await expect(
        new HttpAuthApi(clientFor(status, mutated)).verifyOtp('R1', '123456'),
      ).rejects.toMatchObject({ kind: 'unexpected_body' });
    },
  );

  it('rejects a verify person whose id is not a number', async () => {
    const { status, body } = recorded('POST /auth/verify');
    const mutated = clone(body);
    (mutated.person as Record<string, unknown>).id = '0';
    await expect(
      new HttpAuthApi(clientFor(status, mutated)).verifyOtp('R1', '123456'),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
  });

  it('accepts the recorded GET /me body, including the self phone number', async () => {
    const { status, body } = recorded('GET /me');
    const me = await new HttpAuthApi(clientFor(status, body)).me('token');
    expect(me.person).toMatchObject({
      id: expect.any(Number),
      name: expect.any(String),
      role: expect.any(String),
      vertical_ids: expect.any(Array),
      phone: expect.any(String),
    });
  });

  it.each(['id', 'name', 'role', 'vertical_ids'])(
    'rejects a me body missing %s',
    async (key) => {
      const { status, body } = recorded('GET /me');
      const mutated = clone(body);
      delete (mutated.person as Record<string, unknown>)[key];
      await expect(
        new HttpAuthApi(clientFor(status, mutated)).me('token'),
      ).rejects.toMatchObject({ kind: 'unexpected_body' });
    },
  );

  it('maps the recorded error body to the fixed table', async () => {
    const { status, body } = recorded('error');
    const client = new ApiClient({
      baseUrl: 'https://api.invalid.example',
      fetchImpl: (async () => ({
        status,
        text: async () => JSON.stringify(body),
      })) as unknown as typeof fetch,
    });

    const error = await client.get(ENDPOINTS.me).catch((caught) => caught);

    expect(error).toMatchObject({
      kind: 'unauthorized',
      status: 401,
      code: 'UNAUTHENTICATED',
    });
    expect(String(error)).not.toContain('Authentication is required');
    expect(String(error)).not.toContain('0123456789abcdef');
  });
});
