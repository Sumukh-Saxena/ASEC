import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { ApiError } from '../../src/api/errors';
import { SignInFlow } from '../../src/screens/SignInFlow';

describe('Google Sign-In flow', () => {
  it('calls getGoogleIdToken and passes token to signInWithGoogle', async () => {
    const getGoogleIdToken = jest.fn(async () => 'firebase-id-token');
    const signInWithGoogle = jest.fn(async () => undefined);
    await render(
      <SignInFlow
        signInWithGoogle={signInWithGoogle}
        getGoogleIdToken={getGoogleIdToken}
      />,
    );

    await fireEvent.press(screen.getByText('Sign in with Google'));

    expect(getGoogleIdToken).toHaveBeenCalledTimes(1);
    expect(signInWithGoogle).toHaveBeenCalledWith('firebase-id-token');
  });

  it('shows "Ask your AH to add you" when backend returns 403', async () => {
    const getGoogleIdToken = jest.fn(async () => 'firebase-id-token');
    const signInWithGoogle = jest.fn(async () => {
      throw new ApiError('forbidden', 403, 'UNKNOWN_PERSON');
    });
    await render(
      <SignInFlow
        signInWithGoogle={signInWithGoogle}
        getGoogleIdToken={getGoogleIdToken}
      />,
    );

    await fireEvent.press(screen.getByText('Sign in with Google'));

    expect(await screen.findByText('Ask your AH to add you')).toBeTruthy();
  });

  it('shows a retryable message on network failure', async () => {
    const getGoogleIdToken = jest.fn(async () => 'firebase-id-token');
    const signInWithGoogle = jest.fn(async () => {
      throw new ApiError('network');
    });
    await render(
      <SignInFlow
        signInWithGoogle={signInWithGoogle}
        getGoogleIdToken={getGoogleIdToken}
      />,
    );

    await fireEvent.press(screen.getByText('Sign in with Google'));

    expect(
      await screen.findByText(
        'Could not reach the server. Check your connection and try again.',
      ),
    ).toBeTruthy();
  });
});
