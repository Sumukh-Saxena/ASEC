import { API_BASE_URL as LOCAL_API_BASE_URL } from './config.local';
import { ANDROID_SETTINGS } from './config.generated';

export interface SyntheticIdentity {
  rollNumber: string;
  name: string;
  role: string;
  verticals: string[];
}

export interface AndroidSettings {
  apiBaseUrl?: string;
  googleWebClientId?: string;
  testing?: boolean;
  identities?: SyntheticIdentity[];
  festivalName?: string;
  festivalId?: string;
}

const LOCAL_TEST_URL = 'http://localhost:8765';
const UNCONFIGURED_URL = 'https://api.invalid.example';

export function getAndroidRuntimeConfig(settings: AndroidSettings, debug: boolean) {
  const url = settings.apiBaseUrl ?? '';
  const testing = debug && settings.testing === true && url === LOCAL_TEST_URL;
  const https = /^https:\/\/[^/?#@\s]+(?:\/[^?#\s]*)?$/.test(url);
  return {
    apiBaseUrl: testing || https ? url : UNCONFIGURED_URL,
    googleWebClientId: testing ? '' : settings.googleWebClientId ?? '',
    testing,
    identities: testing ? settings.identities ?? [] : [],
    festivalName: testing ? settings.festivalName : undefined,
    festivalId: testing ? settings.festivalId : undefined,
  };
}

export const ANDROID_CONFIG = getAndroidRuntimeConfig(
  (ANDROID_SETTINGS as AndroidSettings | undefined) ?? { apiBaseUrl: LOCAL_API_BASE_URL },
  typeof __DEV__ !== 'undefined' && __DEV__,
);
export const API_BASE_URL = ANDROID_CONFIG.apiBaseUrl;
export const GOOGLE_WEB_CLIENT_ID = ANDROID_CONFIG.googleWebClientId;
