/**
 * App configuration entry point.
 *
 * `API_BASE_URL` comes from the untracked `src/config.local.ts`, which is
 * created from `src/config.local.example.ts` by
 * `scripts/ensure-local-config.js`. The example's committed default is a
 * clearly fake placeholder, never a real deployment URL.
 *
 * `GOOGLE_WEB_CLIENT_ID` is the public OAuth 2.0 Web client ID from the
 * Firebase project (used by native Google Sign-In to request an ID token for
 * Firebase Auth). It is not a secret.
 */
import { API_BASE_URL as LOCAL_API_BASE_URL } from './config.local';

export const API_BASE_URL = LOCAL_API_BASE_URL;

export const GOOGLE_WEB_CLIENT_ID =
  '1056869674492-ms40a28om2079jj8uufrtj4upf2lss1n.apps.googleusercontent.com';
