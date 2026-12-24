import {
  getAuth,
  GoogleAuthProvider,
  signInWithCredential,
} from '@react-native-firebase/auth';
import { GoogleSignin } from '@react-native-google-signin/google-signin';

let configured = false;

/**
 * Configure native Google Sign-In once with the project's Firebase Web Client ID.
 * Safe to call repeatedly.
 */
export function configureGoogleSignIn(webClientId?: string): void {
  if (configured) {
    return;
  }
  GoogleSignin.configure(webClientId ? { webClientId } : {});
  configured = true;
}

/**
 * Signs in natively via Google Sign-In, exchanges the Google ID token with
 * Firebase Auth, and returns the Firebase ID token for `POST /auth/google`.
 */
export async function getGoogleIdToken(webClientId?: string): Promise<string> {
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
