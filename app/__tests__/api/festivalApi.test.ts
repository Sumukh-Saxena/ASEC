import { ApiClient } from '../../src/api/client';
import { HttpFestivalApi } from '../../src/festival/festivalApi';

const overview = {
  verticals: [
    {
      vertical_id: 4,
      name: 'Logistics',
      heads: [{ person_id: 12, name: 'Head One' }],
      task_progress: {
        total: 8,
        completed: 2,
        in_progress: 3,
        not_started: 3,
      },
    },
  ],
};

const heads = {
  heads: [
    {
      person_id: 12,
      name: 'Head One',
      phone: '+910000000001',
      verticals: [{ vertical_id: 4, name: 'Logistics' }],
    },
  ],
};

const ahContacts = {
  vertical_id: 4,
  ah_contacts: [{ person_id: 13, name: 'AH One', phone: '+910000000002' }],
};

const festivalTask = {
  id: 30,
  assigner: { person_id: 20, name: 'Festival Chief', role: 'FC' },
  assignee: { person_id: 8, name: 'Head Two', role: 'Head' },
  description: 'Prepare the stage',
  status: 'NOT_STARTED',
  cancellation_reason: null,
  cancelled_by_person_id: null,
  cancelled_at: null,
  created_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:00:00+00:00',
};

const announcement = {
  id: 8,
  sender_person_id: 20,
  sender_name: 'Festival Chief',
  content: 'Briefing starts at 9.',
  published_at: '2026-12-14T10:00:00+00:00',
  vertical_ids: [4],
};

const assignees = {
  assignees: [{ person_id: 12, name: 'Head One', role: 'Head' }],
};

function apiFor(body: unknown | unknown[]) {
  const requests: Array<{ url: string; init?: RequestInit }> = [];
  let responseIndex = 0;
  const responses = Array.isArray(body) ? body : [body];
  const fetchImpl = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    requests.push({ url: String(input), init });
    return {
      status: 200,
      text: async () => JSON.stringify(responses[responseIndex++]),
    };
  }) as unknown as typeof fetch;
  return {
    api: new HttpFestivalApi(new ApiClient({
      baseUrl: 'https://api.invalid.example',
      fetchImpl,
    })),
    fetchImpl: fetchImpl as jest.Mock,
    requests,
  };
}

describe('FC/FCO festival read API contracts', () => {
  it('reads overview, Heads directory and one vertical AH contact list', async () => {
    const overviewClient = apiFor(overview);
    await expect(overviewClient.api.overview('token')).resolves.toEqual(overview);
    expect(overviewClient.fetchImpl.mock.calls[0][0]).toBe(
      'https://api.invalid.example/festival/overview',
    );

    const headsClient = apiFor(heads);
    await expect(headsClient.api.heads('token')).resolves.toEqual(heads);
    expect(headsClient.fetchImpl.mock.calls[0][0]).toBe(
      'https://api.invalid.example/festival/heads',
    );

    const contactsClient = apiFor(ahContacts);
    await expect(contactsClient.api.ahContacts('token', 4)).resolves.toEqual(
      ahContacts,
    );
    expect(contactsClient.fetchImpl.mock.calls[0][0]).toBe(
      'https://api.invalid.example/verticals/4/ah-contacts',
    );
  });

  it('rejects malformed response bodies instead of treating them as valid', async () => {
    const client = apiFor({ verticals: [{ vertical_id: 'four' }] });
    await expect(client.api.overview('token')).rejects.toMatchObject({
      kind: 'unexpected_body',
    });
  });

  it('uses the FC task and assignee endpoints without exposing contact fields', async () => {
    const client = apiFor([
      { assignees: [{ person_id: 8, name: 'Head Two', role: 'Head' }] },
      { festival_tasks: [festivalTask] },
      { festival_tasks: [festivalTask] },
      { festival_task: festivalTask },
      { festival_task: { ...festivalTask, status: 'IN_PROGRESS' } },
      { festival_task: { ...festivalTask, status: 'CANCELLED' } },
    ]);
    await client.api.taskAssignees('token');
    await client.api.assignedTasksByMe('token');
    await client.api.assignedTasksToMe('token');
    await client.api.createTask(
      'token',
      { assignee_person_id: 8, description: 'Prepare the stage' },
      'festival-task-key-0001',
    );
    await client.api.updateTaskStatus(
      'token', 30, { status: 'IN_PROGRESS' }, 'festival-status-key-0001',
    );
    await client.api.cancelTask(
      'token', 30, { reason: 'Schedule changed' }, 'festival-cancel-key-0001',
    );
    expect(client.requests.map((request) => request.url)).toEqual([
      'https://api.invalid.example/festival-tasks/assignees',
      'https://api.invalid.example/festival-tasks/assigned-by-me',
      'https://api.invalid.example/festival-tasks/assigned-to-me',
      'https://api.invalid.example/festival-tasks',
      'https://api.invalid.example/festival-tasks/30/status',
      'https://api.invalid.example/festival-tasks/30/cancel',
    ]);
    expect(JSON.parse(String(client.requests[3].init?.body))).toEqual({
      assignee_person_id: 8,
      description: 'Prepare the stage',
    });
    expect((client.requests[5].init?.headers as Record<string, string>)[
      'Idempotency-Key'
    ]).toBe('festival-cancel-key-0001');
  });

  it('publishes, reads the audience feed and reads only the sender history', async () => {
    const client = apiFor([
      { announcement, notification_count: 1 },
      { announcements: [announcement] },
      { announcements: [announcement] },
    ]);
    await client.api.publishAnnouncement(
      'token',
      { content: announcement.content, vertical_ids: [4], all_verticals: false },
      'announcement-key-0001',
    );
    await client.api.announcementFeed('token');
    await client.api.sentAnnouncements('token');
    expect(client.requests.map((request) => request.url)).toEqual([
      'https://api.invalid.example/festival-announcements',
      'https://api.invalid.example/festival-announcements/feed',
      'https://api.invalid.example/festival-announcements/sent',
    ]);
    expect(JSON.parse(String(client.requests[0].init?.body))).toEqual({
      content: announcement.content,
      vertical_ids: [4],
      all_verticals: false,
    });
  });

  it('lists valid FC assignees and updates only the selected task', async () => {
    const client = apiFor([
      assignees,
      { festival_tasks: [festivalTask] },
      { festival_tasks: [festivalTask] },
      { festival_task: festivalTask },
      { festival_task: { ...festivalTask, status: 'IN_PROGRESS' } },
      { festival_task: { ...festivalTask, status: 'CANCELLED' } },
    ]);
    await client.api.taskAssignees('token');
    await client.api.assignedTasksByMe('token');
    await client.api.assignedTasksToMe('token');
    await client.api.createTask(
      'token',
      { assignee_person_id: 12, description: 'Prepare the stage' },
      'festival-task-key-0001',
    );
    await client.api.updateTaskStatus(
      'token', 30, { status: 'IN_PROGRESS' }, 'festival-status-key-0001',
    );
    await client.api.cancelTask(
      'token', 30, { reason: 'Schedule changed' }, 'festival-cancel-key-0001',
    );
    expect(client.requests.map((request) => request.url)).toEqual([
      'https://api.invalid.example/festival-tasks/assignees',
      'https://api.invalid.example/festival-tasks/assigned-by-me',
      'https://api.invalid.example/festival-tasks/assigned-to-me',
      'https://api.invalid.example/festival-tasks',
      'https://api.invalid.example/festival-tasks/30/status',
      'https://api.invalid.example/festival-tasks/30/cancel',
    ]);
    expect(JSON.parse(String(client.requests[3].init?.body))).toEqual({
      assignee_person_id: 12,
      description: 'Prepare the stage',
    });
    expect((client.requests[5].init?.headers as Record<string, string>)[
      'Idempotency-Key'
    ]).toBe('festival-cancel-key-0001');
  });
});
