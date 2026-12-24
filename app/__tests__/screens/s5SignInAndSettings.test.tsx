import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { Linking } from 'react-native';
import packageJson from '../../package.json';
import { Person } from '../../src/api/contract';
import { ApiError } from '../../src/api/errors';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { PushController } from '../../src/push/pushController';
import { HomeScreen } from '../../src/screens/HomeScreen';
import { SignInFlow } from '../../src/screens/SignInFlow';
import { SettingsScreen } from '../../src/screens/SettingsScreen';

const ME: Person = {
  id: 4,
  name: 'Asha User',
  role: 'AH',
  vertical_ids: [1, 2],
};

const MANAGER: Person = {
  id: 2,
  name: 'Head User',
  role: 'Head',
  vertical_ids: [1],
};

async function expireResendCooldown() {
  for (let second = 0; second < 31; second += 1) {
    await act(async () => {
      jest.advanceTimersByTime(1_000);
    });
  }
}

function settingsApi(manager: Person | null, error?: Error): DashboardApi {
  const managers =
    manager === null
      ? []
      : [{ vertical_id: 1, vertical_name: 'PR', manager }];
  return {
    manager: error
      ? jest.fn(async () => {
          throw error;
        })
      : jest.fn(async () => ({ managers })),
  } as unknown as DashboardApi;
}

describe('S5 resend code', () => {
  afterEach(() => {
    jest.useRealTimers();
  });

  it('shows a 30-second cooldown, blocks resend during it, then resends the same roll number', async () => {
    jest.useFakeTimers();
    const requestCode = jest.fn(async () => undefined);
    await render(
      <SignInFlow requestCode={requestCode} verifyCode={jest.fn(async () => undefined)} />,
    );
    await fireEvent.changeText(screen.getByLabelText('Roll number'), 'FAKE-VOL-01');
    await fireEvent.press(screen.getByText('Send code'));
    await waitFor(() => expect(screen.getByText('Enter code')).toBeTruthy());

    const resend = screen.getByTestId('resend-code');
    expect(screen.getByTestId('resend-cooldown')).toBeTruthy();
    expect(resend.props.accessibilityState.disabled).toBe(true);
    await fireEvent.press(resend);
    expect(requestCode).toHaveBeenCalledTimes(1);

    await expireResendCooldown();
    expect(screen.getByTestId('resend-code').props.accessibilityState.disabled).toBe(false);
    await fireEvent.press(screen.getByTestId('resend-code'));
    await waitFor(() => expect(requestCode).toHaveBeenCalledTimes(2));
    expect(requestCode).toHaveBeenNthCalledWith(2, 'FAKE-VOL-01');
    expect(screen.getByText(/If a code was sent, check Discord/)).toBeTruthy();
  });

  it('shows the same neutral guidance when resend is rate limited', async () => {
    jest.useFakeTimers();
    const requestCode = jest
      .fn<Promise<void>, [string]>()
      .mockResolvedValueOnce(undefined)
      .mockRejectedValueOnce(new ApiError('rate_limited', 429, 'RATE_LIMITED'));
    await render(
      <SignInFlow requestCode={requestCode} verifyCode={jest.fn(async () => undefined)} />,
    );
    await fireEvent.changeText(screen.getByLabelText('Roll number'), 'FAKE-VOL-01');
    await fireEvent.press(screen.getByText('Send code'));
    await waitFor(() => expect(screen.getByText('Enter code')).toBeTruthy());
    await expireResendCooldown();
    await fireEvent.press(screen.getByTestId('resend-code'));

    expect(
      await screen.findByText(/If a code was sent, check Discord/),
    ).toBeTruthy();
    expect(screen.queryByText(/Too many attempts/)).toBeNull();
  });

  it('returns to roll-number entry through Use a different roll number', async () => {
    const requestCode = jest.fn(async () => undefined);
    await render(
      <SignInFlow requestCode={requestCode} verifyCode={jest.fn(async () => undefined)} />,
    );
    await fireEvent.changeText(screen.getByLabelText('Roll number'), 'FAKE-VOL-01');
    await fireEvent.press(screen.getByText('Send code'));
    await waitFor(() => expect(screen.getByText('Enter code')).toBeTruthy());
    await fireEvent.press(screen.getByText('Use a different roll number'));

    expect(screen.getByLabelText('Roll number')).toBeTruthy();
    await fireEvent.changeText(screen.getByLabelText('Roll number'), 'FAKE-VOL-03');
    await fireEvent.press(screen.getByText('Send code'));
    await waitFor(() => expect(requestCode).toHaveBeenLastCalledWith('FAKE-VOL-03'));
  });
});

describe('S5 Settings screen', () => {
  const push = {
    getState: () => 'registered',
    subscribe: jest.fn(() => jest.fn()),
  } as unknown as PushController;

  it('shows profile, manager, push status, build version, system settings and sign out', async () => {
    const openSettings = jest.spyOn(Linking, 'openSettings').mockResolvedValue();
    const signOut = jest.fn(async () => undefined);
    await render(
      <SettingsScreen
        me={ME}
        api={settingsApi(MANAGER)}
        getToken={async () => 'token'}
        push={push}
        onSignOut={signOut}
      />,
    );

    await waitFor(() => expect(screen.getByText('PR: Head User')).toBeTruthy());
    expect(screen.getByText('Asha User')).toBeTruthy();
    expect(screen.getByText('AH')).toBeTruthy();
    expect(screen.getByText('1, 2')).toBeTruthy();
    expect(screen.getByText('Notifications: on')).toBeTruthy();
    expect(screen.getByText(`Version ${packageJson.version}`)).toBeTruthy();
    await fireEvent.press(screen.getByTestId('settings-system-settings'));
    expect(openSettings).toHaveBeenCalledTimes(1);
    await fireEvent.press(screen.getByText('Sign out'));
    expect(signOut).toHaveBeenCalledTimes(1);
    openSettings.mockRestore();
  });

  it('renders no manager when the API returns null', async () => {
    await render(
      <SettingsScreen
        me={ME}
        api={settingsApi(null)}
        getToken={async () => 'token'}
        push={push}
        onSignOut={jest.fn()}
      />,
    );
    expect(await screen.findByText('No manager listed')).toBeTruthy();
  });

  it('keeps profile and sign out available when the manager read fails', async () => {
    await render(
      <SettingsScreen
        me={ME}
        api={settingsApi(null, new ApiError('network'))}
        getToken={async () => 'token'}
        push={push}
        onSignOut={jest.fn()}
      />,
    );
    expect(await screen.findByText(/Could not load manager/)).toBeTruthy();
    expect(screen.getByText('Asha User')).toBeTruthy();
    expect(screen.getByText('Sign out')).toBeTruthy();
  });

  it('retries a failed manager read without replacing the Settings screen', async () => {
    const manager = jest
      .fn()
      .mockRejectedValueOnce(new ApiError('network'))
      .mockResolvedValueOnce({
        managers: [{ vertical_id: 1, vertical_name: 'PR', manager: MANAGER }],
      });
    await render(
      <SettingsScreen
        me={ME}
        api={{ manager } as unknown as DashboardApi}
        getToken={async () => 'token'}
        push={push}
        onSignOut={jest.fn()}
      />,
    );
    await screen.findByText(/Could not load manager/);
    await fireEvent.press(screen.getByTestId('settings-manager-retry'));
    expect(await screen.findByText('PR: Head User')).toBeTruthy();
    expect(manager).toHaveBeenCalledTimes(2);
  });
});

describe('S5 Settings navigation', () => {
  it.each(['Volunteer', 'AH', 'Head', 'Admin'])(
    'opens Settings from %s home',
    async (role) => {
      const openSettings = jest.fn();
      await render(
        <HomeScreen
          me={{ ...ME, role }}
          onSignOut={jest.fn()}
          onOpenSettings={openSettings}
        />,
      );
      await fireEvent.press(screen.getByText('Settings'));
      expect(openSettings).toHaveBeenCalledTimes(1);
    },
  );
});
