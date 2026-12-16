import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { AdminDashboardResponse } from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { AdminDashboardScreen } from '../../src/screens/AdminDashboardScreen';

function dashboard(
  overrides: Partial<AdminDashboardResponse> = {},
): AdminDashboardResponse {
  return {
    messages: { total: 30, last_24h: 4, unknown_sender_last_24h: 2 },
    buckets: { PENDING: 3, PROCESSED: 12 },
    relevance: { relevant: 8, irrelevant: 2, failed: 1, unclassified: 1 },
    proposals: { pending_review: 2, accepted: 9, rejected: 1 },
    tasks: {
      total: 8,
      by_status: { NOT_STARTED: 3, IN_PROGRESS: 2, COMPLETED: 3 },
      by_vertical: [
        {
          vertical_id: 1,
          total: 5,
          by_status: { NOT_STARTED: 2, COMPLETED: 3 },
        },
      ],
    },
    notifications: {
      pending: 1,
      delivered: 46,
      retrying: 2,
      exhausted: 0,
      no_endpoint: 1,
    },
    backlog: { unprocessed_buckets: 3, oldest_age_seconds: 120 },
    otp: { failed_last_24h: 1 },
    system: { processing_paused: false, delivery_paused: true },
    ...overrides,
  };
}

function makeApi(response: AdminDashboardResponse | Error): DashboardApi {
  return {
    admin: jest.fn(async () => {
      if (response instanceof Error) {
        throw response;
      }
      return response;
    }),
  } as unknown as DashboardApi;
}

describe('AdminDashboardScreen', () => {
  it('loads GET /dashboard/admin and renders every read-only count', async () => {
    const api = makeApi(dashboard());

    await render(
      <AdminDashboardScreen api={api} getToken={async () => 'session-token'} />,
    );

    await waitFor(() =>
      expect(screen.getByText('Admin dashboard')).toBeTruthy(),
    );
    expect(api.admin).toHaveBeenCalledWith('session-token');
    expect(screen.getByText('Messages total: 30')).toBeTruthy();
    expect(screen.getByText('Messages last 24h: 4')).toBeTruthy();
    expect(
      screen.getByText('Unknown sender messages last 24h: 2'),
    ).toBeTruthy();
    expect(screen.getByText('Bucket PENDING: 3')).toBeTruthy();
    expect(screen.getByText('Bucket PROCESSED: 12')).toBeTruthy();
    expect(screen.getByText('Relevant messages: 8')).toBeTruthy();
    expect(screen.getByText('Irrelevant messages: 2')).toBeTruthy();
    expect(screen.getByText('Failed relevance checks: 1')).toBeTruthy();
    expect(screen.getByText('Unclassified messages: 1')).toBeTruthy();
    expect(screen.getByText('Proposals pending review: 2')).toBeTruthy();
    expect(screen.getByText('Proposals accepted: 9')).toBeTruthy();
    expect(screen.getByText('Proposals rejected: 1')).toBeTruthy();
    expect(screen.getByText('Tasks total: 8')).toBeTruthy();
    expect(screen.getByText('Task status NOT_STARTED: 3')).toBeTruthy();
    expect(screen.getByText('Task status IN_PROGRESS: 2')).toBeTruthy();
    expect(screen.getByText('Task status COMPLETED: 3')).toBeTruthy();
    expect(screen.getByText('Vertical 1 tasks total: 5')).toBeTruthy();
    expect(screen.getByText('Vertical 1 status NOT_STARTED: 2')).toBeTruthy();
    expect(screen.getByText('Vertical 1 status COMPLETED: 3')).toBeTruthy();
    expect(screen.getByText('Notifications pending: 1')).toBeTruthy();
    expect(screen.getByText('Notifications delivered: 46')).toBeTruthy();
    expect(screen.getByText('Notifications retrying: 2')).toBeTruthy();
    expect(screen.getByText('Notifications exhausted: 0')).toBeTruthy();
    expect(screen.getByText('Notifications without endpoint: 1')).toBeTruthy();
    expect(screen.getByText('Unprocessed buckets: 3')).toBeTruthy();
    expect(screen.getByText('Oldest bucket age: 120 seconds')).toBeTruthy();
    expect(screen.getByText('Failed sign-in codes last 24h: 1')).toBeTruthy();
    expect(screen.getByText('Processing: active')).toBeTruthy();
    expect(screen.getByText('Delivery: paused')).toBeTruthy();

    expect(screen.queryByText('Pause processing')).toBeNull();
    expect(screen.queryByText('Resume processing')).toBeNull();
    expect(screen.queryByText('Pause delivery')).toBeNull();
    expect(screen.queryByText('Resume delivery')).toBeNull();
    expect(screen.queryByText('Export')).toBeNull();
  });

  it('shows no age when the backlog has no unprocessed bucket age', async () => {
    const api = makeApi(
      dashboard({
        backlog: { unprocessed_buckets: 0, oldest_age_seconds: null },
      }),
    );

    await render(
      <AdminDashboardScreen api={api} getToken={async () => 'session-token'} />,
    );

    await waitFor(() =>
      expect(screen.getByText('Oldest bucket age: none')).toBeTruthy(),
    );
  });

  it('retries a network error without leaving the screen', async () => {
    const admin = jest
      .fn()
      .mockRejectedValueOnce(new ApiError('network'))
      .mockResolvedValueOnce(dashboard());
    const api = { admin } as unknown as DashboardApi;

    await render(
      <AdminDashboardScreen api={api} getToken={async () => 'session-token'} />,
    );

    await waitFor(() =>
      expect(
        screen.getByText(
          'Could not reach the server. Check your connection and try again.',
        ),
      ).toBeTruthy(),
    );
    await fireEvent.press(screen.getByText('Retry'));
    await waitFor(() =>
      expect(screen.getByText('Admin dashboard')).toBeTruthy(),
    );
    expect(admin).toHaveBeenCalledTimes(2);
  });

  it('does not call the API without a session token', async () => {
    const api = makeApi(dashboard());

    await render(
      <AdminDashboardScreen api={api} getToken={async () => null} />,
    );

    await waitFor(() =>
      expect(
        screen.getByText('Your session expired. Please sign in again.'),
      ).toBeTruthy(),
    );
    expect(api.admin).not.toHaveBeenCalled();
  });
});
