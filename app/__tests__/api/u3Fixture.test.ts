import recordedFixture from '../fixtures/real-api-shapes.json';
import { ApiClient, newIdempotencyKey } from '../../src/api/client';
import { HttpDashboardApi } from '../../src/dashboard/dashboardApi';
import { HttpNotificationsApi } from '../../src/notifications/notificationsApi';
import { HttpTasksApi } from '../../src/tasks/tasksApi';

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

describe('U3 recorded structure fixture', () => {
  it('validates recorded GET /notifications (non-empty and empty)', async () => {
    const nonEmpty = recorded('GET /notifications');
    const res1 = await new HttpNotificationsApi(
      clientFor(nonEmpty.status, nonEmpty.body),
    ).list('tok');
    expect(res1.notifications.length).toBeGreaterThan(0);

    const empty = recorded('GET /notifications (empty)');
    const res2 = await new HttpNotificationsApi(
      clientFor(empty.status, empty.body),
    ).list('tok', true);
    expect(res2.notifications).toEqual([]);
  });

  it('validates recorded POST /notifications/{id}/read', async () => {
    const { status, body } = recorded('POST /notifications/{id}/read');
    const res = await new HttpNotificationsApi(clientFor(status, body)).markRead(
      'tok',
      1,
      newIdempotencyKey(),
    );
    expect(typeof res.notification_id).toBe('number');
    expect(typeof res.read).toBe('boolean');
  });

  it('validates recorded GET /tasks (empty and non-empty) and GET /tasks/{id}', async () => {
    const empty = recorded('GET /tasks (empty)');
    const resEmpty = await new HttpTasksApi(
      clientFor(empty.status, empty.body),
    ).list('tok');
    expect(resEmpty.tasks).toEqual([]);

    const nonEmpty = recorded('GET /tasks');
    const resList = await new HttpTasksApi(
      clientFor(nonEmpty.status, nonEmpty.body),
    ).list('tok');
    expect(resList.tasks.length).toBeGreaterThan(0);

    const detail = recorded('GET /tasks/{id}');
    const resDetail = await new HttpTasksApi(
      clientFor(detail.status, detail.body),
    ).get('tok', 1);
    expect(typeof resDetail.task.id).toBe('number');
  });

  it('validates recorded GET /dashboard/volunteer and GET /dashboard/ah', async () => {
    const vol = recorded('GET /dashboard/volunteer');
    const resVol = await new HttpDashboardApi(
      clientFor(vol.status, vol.body),
    ).volunteer('tok');
    expect(resVol.tasks.length).toBeGreaterThan(0);

    const ah = recorded('GET /dashboard/ah');
    const resAh = await new HttpDashboardApi(
      clientFor(ah.status, ah.body),
    ).ah('tok');
    expect(resAh.created_tasks.length).toBeGreaterThan(0);
    expect(resAh.volunteers.length).toBeGreaterThan(0);
  });
});
