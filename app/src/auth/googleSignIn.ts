import {
  getAuth,
  GoogleAuthProvider,
  signInWithCredential,
} from '@react-native-firebase/auth';
import { GoogleSignin } from '@react-native-google-signin/google-signin';
import { GOOGLE_WEB_CLIENT_ID } from '../config';

let configured = false;

/**
 * Configure native Google Sign-In once with the project's Firebase Web Client ID
 * (defaults to `GOOGLE_WEB_CLIENT_ID` in `src/config.ts`). Safe to call repeatedly.
 */
export function configureGoogleSignIn(
  webClientId: string = GOOGLE_WEB_CLIENT_ID,
): void {
  if (configured) {
    return;
  }
  GoogleSignin.configure({ webClientId });
  configured = true;
}

/**
 * Signs in natively via Google Sign-In, exchanges the Google ID token with
 * Firebase Auth, and returns the Firebase ID token for `POST /auth/google`.
 */
export async function getGoogleIdToken(
  webClientId: string = GOOGLE_WEB_CLIENT_ID,
): Promise<string> {
  configureGoogleSignIn(webClientId);
  await GoogleSignin.hasPlayServices({ showPlayServicesUpdateDialog: true });
  const signInResult = await GoogleSignin.signIn();
  const googleIdToken = signInResult.data?.idToken;
  if (!googleIdToken) {
    throw new Error('Google Sign-In did not return an ID token.');
  }
  const credential = GoogleAuthProvider.credential(googleIdToken);
  const userCredential = await signInWithCredential(getAuth(), credential);
  return userCredential.user.getIdToken(true);
}
