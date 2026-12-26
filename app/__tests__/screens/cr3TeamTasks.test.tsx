import React from 'react';
import { Linking } from 'react-native';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { PersonTasksResponse } from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { TeamScreen } from '../../src/screens/TeamScreen';
import { TeamApi } from '../../src/teamApi';

function personTasks(overrides: Partial<PersonTasksResponse> = {}): PersonTasksResponse {
  return {
    person_id: 7,
    tasks: [
      {
        id: 22,
        description: 'Prepare the stage',
        status: 'APPROVED',
        vertical: { id: 2, name: 'Decor' },
        task_state: 'IN_PROGRESS',
        assignment_status: 'ACCEPTED',
      },
    ],
    ...overrides,
  };
}

function makeTeamApi(overrides: Partial<TeamApi> = {}): TeamApi {
  return {
    overview: jest.fn(async () => ({
      members: [{ person_id: 7, name: 'Volunteer One', role: 'Volunteer' }],
    })),
    members: jest.fn(async () => ({ members: [] })),
    tasks: jest.fn(async () => personTasks()),
    ...overrides,
  };
}

describe('CR3 My Team current tasks', () => {
  it('opens an AH’s direct volunteer’s current tasks read-only', async () => {
    const api = makeTeamApi();

    await render(
      <TeamScreen api={api} getToken={async () => 'token'} role="AH" />,
    );

    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
    await fireEvent.press(screen.getByText('Volunteer One'));

    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(api.tasks).toHaveBeenCalledWith('token', 7);
    expect(screen.getByText('Status: APPROVED')).toBeTruthy();
    expect(screen.getByText('Vertical: Decor')).toBeTruthy();
    expect(screen.getByText('Task: IN_PROGRESS')).toBeTruthy();
    expect(screen.getByText('Assignment: ACCEPTED')).toBeTruthy();
    expect(screen.getByText('Assigned tasks')).toBeTruthy();

    await fireEvent.press(screen.getByText('‹ Back to team'));
    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
  });

  it('lets a Head drill into an AH and then read a volunteer’s tasks', async () => {
    const api = makeTeamApi({
      overview: jest.fn(async () => ({
        members: [{ person_id: 3, name: 'AH One', role: 'AH' }],
      })),
      members: jest.fn(async () => ({
        members: [{ person_id: 7, name: 'Volunteer One', role: 'Volunteer' }],
      })),
    });

    await render(
      <TeamScreen api={api} getToken={async () => 'token'} role="Head" />,
    );

    await waitFor(() => expect(screen.getByText('AH One')).toBeTruthy());
    expect(api.members).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByText('AH One'));
    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
    expect(api.members).toHaveBeenCalledWith('token', 3);

    await fireEvent.press(screen.getByText('Volunteer One'));
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(api.tasks).toHaveBeenCalledWith('token', 7);
  });

  it('opens an AH’s tasks before showing their team', async () => {
    const api = makeTeamApi({
      overview: jest.fn(async () => ({
        members: [{ person_id: 3, name: 'AH One', role: 'AH' }],
      })),
    });

    await render(
      <TeamScreen api={api} getToken={async () => 'token'} role="Head" />,
    );

    await waitFor(() => expect(screen.getByText('AH One')).toBeTruthy());
    await fireEvent.press(screen.getByText('AH One'));
    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(api.tasks).toHaveBeenCalledWith('token', 3);
    expect(api.members).toHaveBeenCalledWith('token', 3);
  });

  it('opens the dialer separately and handles a missing number', async () => {
    const dial = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
    const api = makeTeamApi({
      overview: jest.fn(async () => ({ members: [
        { person_id: 7, name: 'Volunteer One', role: 'Volunteer', phone: '+12025550101' },
        { person_id: 8, name: 'Volunteer Two', role: 'Volunteer', phone: 'None' },
      ] })),
    });
    try {
      await render(<TeamScreen api={api} getToken={async () => 'token'} role="AH" />);
      await fireEvent.press(await screen.findByLabelText('Call Volunteer One'));
      await waitFor(() => expect(dial).toHaveBeenCalledWith('tel:+12025550101'));
      expect(api.tasks).not.toHaveBeenCalled();
      expect(screen.getByText('No number yet')).toBeTruthy();
      expect(screen.queryByLabelText('Call Volunteer Two')).toBeNull();
    } finally {
      dial.mockRestore();
    }
  });

  it('shows the empty state when a person has no current tasks', async () => {
    const api = makeTeamApi({
      tasks: jest.fn(async () => personTasks({ person_id: 7, tasks: [] })),
    });

    await render(
      <TeamScreen api={api} getToken={async () => 'token'} role="AH" />,
    );

    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
    await fireEvent.press(screen.getByText('Volunteer One'));

    await waitFor(() => expect(screen.getByText('No current tasks.')).toBeTruthy());
  });

  it('shows a retryable error without leaking task content', async () => {
    const tasks = jest
      .fn()
      .mockRejectedValueOnce(new ApiError('network'))
      .mockResolvedValue(personTasks());
    const api = makeTeamApi({ tasks });

    await render(
      <TeamScreen api={api} getToken={async () => 'token'} role="AH" />,
    );

    await waitFor(() => expect(screen.getByText('Volunteer One')).toBeTruthy());
    await fireEvent.press(screen.getByText('Volunteer One'));

    await waitFor(() =>
      expect(screen.getByText(/Could not reach the server/)).toBeTruthy(),
    );
    await fireEvent.press(screen.getByText('Retry'));

    await waitFor(() => expect(screen.getByText('Prepare the stage')).toBeTruthy());
    expect(tasks).toHaveBeenCalledTimes(2);
  });
});
