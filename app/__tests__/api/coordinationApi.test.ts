import { ApiClient } from '../../src/api/client';
import { HttpCoordinationApi } from '../../src/coordination/coordinationApi';

const tracking = {
  pending_requests: [
    {
      request_id: 5,
      task_id: 22,
      requester_person_id: 4,
      requester_name: 'AH One',
      request_message: 'Need help',
      source_vertical_id: 1,
      source_vertical_name: 'Decor',
      responsible_vertical_id: 2,
      responsible_vertical_name: 'Logistics',
      task_description: 'Move chairs',
      created_at: '2026-12-14T10:00:00+00:00',
      elapsed_seconds: 5400,
      stale: false,
    },
  ],
  decided_requests: [
    {
      request_id: 6,
      task_id: 23,
      decision: 'APPROVED',
      decision_message: null,
      decider_person_id: 20,
      decider_name: 'Coordinator One',
      decider_role: 'FCO',
      decided_at: '2026-12-14T11:00:00+00:00',
    },
  ],
  outstanding_tasks: [
    {
      task_id: 22,
      description: 'Move chairs',
      source_vertical_id: 1,
      source_vertical_name: 'Decor',
      responsible_vertical_id: 2,
      responsible_vertical_name: 'Logistics',
      approval_state: 'APPROVED',
      assignment_mode: 'OPEN',
      people_needed: 2,
      people_needed_unlimited: false,
      accepted_count: 1,
      completed_count: 0,
      created_at: '2026-12-14T09:00:00+00:00',
      elapsed_seconds: 90000,
    },
  ],
};

const escalation = {
  id: 9,
  task_id: 22,
  approval_request_id: 5,
  title: 'Stage access blocked',
  description: 'Conflicting instructions',
  status: 'ESCALATED_TO_FCO',
  raised_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:00:00+00:00',
  raised_by: { person_id: 4, name: 'AH One', role: 'AH' },
  handler_person_id: null,
  task: {
    id: 22,
    description: 'Move chairs',
    task_type: 'CROSS_VERTICAL',
    approval_state: 'PENDING',
    cancellation: 'NONE',
    created_at: '2026-12-14T09:00:00+00:00',
    source_vertical_id: 1,
    source_vertical_name: 'Decor',
    responsible_vertical_id: 2,
    responsible_vertical_name: 'Logistics',
    request_message: 'Need help',
  },
  history: [
    {
      id: 1,
      action_type: 'STATUS_CHANGED',
      old_status: 'ESCALATED_TO_FCO',
      new_status: 'RECEIVED',
      details: null,
      actor_person_id: 20,
      actor_name: 'Coordinator One',
      actor_role: 'FCO',
      acted_at: '2026-12-14T10:30:00+00:00',
    },
  ],
  task_history: [],
};

function apiFor(body: unknown | unknown[]) {
  const requests: Array<{ url: string; init?: RequestInit }> = [];
  let responseIndex = 0;
  const responses = Array.isArray(body) ? body : [body];
  const fetchImpl = jest.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      requests.push({ url: String(input), init });
      return {
        status: 200,
        text: async () => JSON.stringify(responses[responseIndex++]),
      };
    },
  ) as unknown as typeof fetch;
  return {
    api: new HttpCoordinationApi(
      new ApiClient({ baseUrl: 'https://api.invalid.example', fetchImpl }),
    ),
    fetchImpl: fetchImpl as jest.Mock,
    requests,
  };
}

describe('FCO coordination API contracts', () => {
  it('reads tracking, sends a nudge and uses escalation paths', async () => {
    const client = apiFor([
      tracking,
      {
        item_type: 'APPROVAL_REQUEST',
        item_id: 5,
        nudged_person_ids: [2],
        skipped_person_ids: [],
        notified: 1,
      },
      { escalations: [escalation] },
      { escalation },
      { escalation: { ...escalation, status: 'RECEIVED' } },
      { escalation },
    ]);
    await expect(client.api.tracking('token')).resolves.toEqual(tracking);
    await client.api.nudge(
      'token',
      { item_type: 'APPROVAL_REQUEST', item_id: 5 },
      'nudge-key-0001',
    );
    await client.api.escalations('token');
    await client.api.escalation('token', 9);
    await client.api.updateEscalationStatus(
      'token',
      9,
      { status: 'RECEIVED' },
      'escalation-status-key-0001',
    );
    await client.api.addEscalationAction(
      'token',
      9,
      { details: 'Called the Head' },
      'escalation-action-key-0001',
    );
    expect(client.requests.map((request) => request.url)).toEqual([
      'https://api.invalid.example/coordination/tracking',
      'https://api.invalid.example/coordination/nudges',
      'https://api.invalid.example/coordination/escalations',
      'https://api.invalid.example/coordination/escalations/9',
      'https://api.invalid.example/coordination/escalations/9/status',
      'https://api.invalid.example/coordination/escalations/9/actions',
    ]);
    expect(JSON.parse(String(client.requests[1].init?.body))).toEqual({
      item_type: 'APPROVAL_REQUEST',
      item_id: 5,
    });
    expect(
      (client.requests[1].init?.headers as Record<string, string>)[
        'Idempotency-Key'
      ],
    ).toBe('nudge-key-0001');
    expect(JSON.parse(String(client.requests[4].init?.body))).toEqual({
      status: 'RECEIVED',
    });
    expect(JSON.parse(String(client.requests[5].init?.body))).toEqual({
      details: 'Called the Head',
    });
  });

  it('rejects malformed tracking and escalation bodies', async () => {
    const trackingClient = apiFor({ pending_requests: [{ request_id: 'five' }] });
    await expect(trackingClient.api.tracking('token')).rejects.toMatchObject({
      kind: 'unexpected_body',
    });

    const escalationClient = apiFor({
      escalations: [{ id: 9, status: 'UNKNOWN' }],
    });
    await expect(
      escalationClient.api.escalations('token'),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
  });

  it('raises an escalation with idempotency key and validates the response', async () => {
    const raised = {
      id: 9,
      task_id: 22,
      approval_request_id: 5,
      title: 'Need clarification',
      description: 'Please review',
      raised_by_person_id: 4,
      status: 'ESCALATED_TO_FCO',
      raised_at: '2026-12-14T10:00:00+00:00',
      updated_at: '2026-12-14T10:00:00+00:00',
    };
    const client = apiFor({ escalation: raised, notified: 1 });
    await expect(
      client.api.raiseEscalation(
        'token',
        {
          item_type: 'APPROVAL_REQUEST',
          item_id: 5,
          title: 'Need clarification',
          description: 'Please review',
        },
        'escalation-raise-key-0001',
      ),
    ).resolves.toEqual({ escalation: raised, notified: 1 });
    expect(client.requests[0].url).toBe(
      'https://api.invalid.example/coordination/escalations',
    );
    expect(client.requests[0].init?.method).toBe('POST');
    expect(JSON.parse(String(client.requests[0].init?.body))).toEqual({
      item_type: 'APPROVAL_REQUEST',
      item_id: 5,
      title: 'Need clarification',
      description: 'Please review',
    });
    expect(
      (client.requests[0].init?.headers as Record<string, string>)[
        'Idempotency-Key'
      ],
    ).toBe('escalation-raise-key-0001');

    const missingTitle = apiFor({
      escalation: { ...raised, title: undefined },
      notified: 1,
    });
    await expect(
      missingTitle.api.raiseEscalation(
        'token',
        { item_type: 'APPROVAL_REQUEST', item_id: 5, title: 'x' },
        'escalation-raise-key-0003',
      ),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });

    const malformed = apiFor({ escalation: raised, notified: 'one' });
    await expect(
      malformed.api.raiseEscalation(
        'token',
        { item_type: 'APPROVAL_REQUEST', item_id: 5, title: 'x' },
        'escalation-raise-key-0002',
      ),
    ).rejects.toMatchObject({ kind: 'unexpected_body' });
  });

  it('accepts the raiser status-only escalation shape', async () => {
    const raiser = {
      id: 9,
      title: 'Stage access blocked',
      description: null,
      status: 'UNDER_REVIEW',
      raised_at: '2026-12-14T10:00:00+00:00',
      updated_at: '2026-12-14T11:00:00+00:00',
    };
    const client = apiFor({ escalation: raiser });
    await expect(client.api.escalation('token', 9)).resolves.toEqual({
      escalation: raiser,
    });
  });
});
