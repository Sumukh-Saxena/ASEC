import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';

jest.mock('@react-navigation/native', () => {
  const ReactLib = require('react');
  return {
    NavigationContainer: ({ children }: { children: React.ReactNode }) =>
      ReactLib.createElement(ReactLib.Fragment, null, children),
    useNavigationContainerRef: () => ({
      isReady: () => true,
      navigate: jest.fn(),
    }),
  };
});

jest.mock('@react-navigation/native-stack', () => {
  const ReactLib: typeof import('react') = require('react');
  const collectScreens = (node: unknown): Array<Record<string, unknown>> => {
    if (!node) {
      return [];
    }
    if (Array.isArray(node)) {
      return node.flatMap(collectScreens);
    }
    if (!ReactLib.isValidElement(node)) {
      return [];
    }
    const element = node as { type?: unknown; props: Record<string, unknown> };
    if (element.type === ReactLib.Fragment) {
      return collectScreens(element.props.children);
    }
    return [element.props];
  };

  return {
    createNativeStackNavigator: () => {
      const Screen = () => null;
      const Navigator = ({ children }: { children: React.ReactNode }) => {
        const screens = collectScreens(children);
        const screenNames = screens.map((s) => String(s.name));
        const [stack, setStack] = ReactLib.useState<
          Array<{ name: string; params?: unknown }>
        >(() => (screenNames.length > 0 ? [{ name: screenNames[0] }] : []));

        // Reconcile stack when declared screens change, matching React Navigation:
        // keep routes whose name still exists; if none remain, reset to screens[0].
        const reconciled = stack.filter((entry) =>
          screenNames.includes(entry.name),
        );
        const activeStack =
          reconciled.length > 0
            ? reconciled
            : screenNames.length > 0
              ? [{ name: screenNames[0] }]
              : [];

        const navigation = {
          navigate: (name: string, params?: unknown) =>
            setStack((prev) => {
              const base = prev.filter((e) => screenNames.includes(e.name));
              const current =
                base.length > 0
                  ? base
                  : screenNames.length > 0
                    ? [{ name: screenNames[0] }]
                    : [];
              return [...current, { name, params }];
            }),
          goBack: () =>
            setStack((prev) => (prev.length > 1 ? prev.slice(0, -1) : prev)),
          replace: (name: string, params?: unknown) =>
            setStack((prev) => [...prev.slice(0, -1), { name, params }]),
        };

        const top = activeStack[activeStack.length - 1];
        const current = top
          ? screens.find((candidate) => candidate.name === top.name)
          : undefined;
        if (!current) {
          return null;
        }
        const renderScreen = current.children;
        return typeof renderScreen === 'function'
          ? renderScreen({ navigation, route: { params: top.params ?? {} } })
          : null;
      };
      return { Navigator, Screen };
    },
  };
});

import { SessionController, SessionState } from '../../src/auth/sessionController';
import { DashboardApi } from '../../src/dashboard/dashboardApi';
import { RootNavigator } from '../../src/navigation/RootNavigator';

function createMocks() {
  const startDiscordLink = jest.fn(async () => {
    throw new Error('HTTP 500: Discord OAuth not configured');
  });
  const signOut = jest.fn(async () => undefined);
  const controller = {
    getToken: jest.fn(async () => 'session-token'),
    signOut,
    startDiscordLink,
    saveMyPhone: jest.fn(async () => undefined),
  } as unknown as SessionController;

  const dashboardApi = {
    verticals: jest.fn(async () => ({ verticals: [] })),
    head: jest.fn(async () => ({
      vertical: { id: 1, name: 'PR' },
      attention: { approvals: 0, open_tasks: 0, unanswered_escalations: 0 },
      tasks: [],
    })),
    ah: jest.fn(async () => ({
      vertical: { id: 1, name: 'PR' },
      attention: { approvals: 0, open_tasks: 0, unanswered_escalations: 0 },
      tasks: [],
    })),
    manager: jest.fn(async () => ({ managers: [] })),
  } as unknown as DashboardApi;

  return { controller, dashboardApi, startDiscordLink, signOut };
}

describe('Discord onboarding Skip for now', () => {
  it('exits onboarding to Home without calling Discord OAuth or clearing auth/role', async () => {
    const { controller, dashboardApi, startDiscordLink, signOut } = createMocks();
    const initialState: SessionState = {
      status: 'signedIn',
      me: {
        id: 8,
        name: 'Head User',
        role: 'Head',
        vertical_ids: [1],
        discord_linked: false,
      },
    };

    const rendered = await render(
      <RootNavigator
        controller={controller}
        state={initialState}
        dashboardApi={dashboardApi}
      />,
    );

    expect(screen.getByText('Connect Discord (Optional)')).toBeTruthy();

    await fireEvent.press(screen.getByText('Skip for now'));

    await waitFor(() => expect(screen.getByText('Signed in')).toBeTruthy());
    expect(screen.queryByText('Connect Discord (Optional)')).toBeNull();
    expect(screen.getByText('Head User')).toBeTruthy();
    expect(screen.getByText('Head')).toBeTruthy();
    expect(startDiscordLink).not.toHaveBeenCalled();
    expect(signOut).not.toHaveBeenCalled();

    // Rerendering with a fresh state object must not reset skip state.
    await rendered.rerender(
      <RootNavigator
        controller={controller}
        state={{
          status: 'signedIn',
          me: {
            id: 8,
            name: 'Head User',
            role: 'Head',
            vertical_ids: [1],
            discord_linked: false,
          },
        }}
        dashboardApi={dashboardApi}
      />,
    );
    expect(screen.getByText('Signed in')).toBeTruthy();
    expect(screen.queryByText('Connect Discord (Optional)')).toBeNull();

    // Navigating to Settings must not reset skip state.
    await fireEvent.press(screen.getByText('Settings'));
    await waitFor(() =>
      expect(screen.getByTestId('settings-system-settings')).toBeTruthy(),
    );
    expect(screen.queryByText('Connect Discord (Optional)')).toBeNull();

    await rendered.unmount();
  });

  it('preserves reconnect ConnectDiscord Skip navigating back to Home', async () => {
    const { controller, dashboardApi, startDiscordLink } = createMocks();
    const state: SessionState = {
      status: 'signedIn',
      me: {
        id: 8,
        name: 'Head User',
        role: 'Head',
        vertical_ids: [1],
        discord_linked: false,
      },
    };

    const rendered = await render(
      <RootNavigator
        controller={controller}
        state={state}
        dashboardApi={dashboardApi}
      />,
    );

    // Skip initial onboarding.
    await fireEvent.press(screen.getByText('Skip for now'));
    await waitFor(() => expect(screen.getByText('Signed in')).toBeTruthy());

    // Open reconnect flow from Home warning banner.
    await fireEvent.press(screen.getByText('Connect Discord'));
    await waitFor(() =>
      expect(screen.getByText('Connect Discord (Optional)')).toBeTruthy(),
    );

    // Skip from reconnect flow should navigate back to Home.
    await fireEvent.press(screen.getByText('Skip for now'));
    await waitFor(() => expect(screen.getByText('Signed in')).toBeTruthy());
    expect(screen.queryByText('Connect Discord (Optional)')).toBeNull();
    expect(startDiscordLink).not.toHaveBeenCalled();

    await rendered.unmount();
  });
});
