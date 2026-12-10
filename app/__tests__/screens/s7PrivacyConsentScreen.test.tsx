import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { PrivacyConsentScreen } from '../../src/screens/PrivacyConsentScreen';

describe('S7 privacy consent screen', () => {
  it('displays the exact server notice and submits the current version', async () => {
    const accept = jest.fn(async () => undefined);
    await render(<PrivacyConsentScreen notice={{ version: 'current-v3', text: 'Exact server text\nWith original line breaks.' }} onAccept={accept} onSignOut={jest.fn()} />);
    expect(screen.getByText('Exact server text\nWith original line breaks.')).toBeTruthy();
    await fireEvent.press(screen.getByText('I agree and continue'));
    await waitFor(() => expect(accept).toHaveBeenCalledTimes(1));
  });

  it('offers Retry and Sign out after a consent check fails', async () => {
    const retry = jest.fn(async () => undefined); const signOut = jest.fn(async () => undefined);
    await render(<PrivacyConsentScreen error onRetry={retry} onSignOut={signOut} />);
    await fireEvent.press(screen.getByText('Retry'));
    await fireEvent.press(screen.getByText('Sign out'));
    expect(retry).toHaveBeenCalledTimes(1);
    expect(signOut).toHaveBeenCalledTimes(1);
  });
});
