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

function apiFor(body: unknown) {
  const fetchImpl = jest.fn(async () => ({
    status: 200,
    text: async () => JSON.stringify(body),
  })) as unknown as typeof fetch;
  return {
    api: new HttpFestivalApi(new ApiClient({
      baseUrl: 'https://api.invalid.example',
      fetchImpl,
    })),
    fetchImpl: fetchImpl as jest.Mock,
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
});
