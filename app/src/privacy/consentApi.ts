import { ApiClient } from '../api/client';
import {
  ConsentRecordResponse,
  ConsentStatusResponse,
  ENDPOINTS,
  PrivacyNoticeResponse,
} from '../api/contract';
import { ApiError } from '../api/errors';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isConsentStatus(value: unknown): value is ConsentStatusResponse {
  return isRecord(value) &&
    (typeof value.required_version === 'string' || value.required_version === null) &&
    (typeof value.accepted_version === 'string' || value.accepted_version === null) &&
    (typeof value.accepted_at === 'string' || value.accepted_at === null);
}

function isNotice(value: unknown): value is PrivacyNoticeResponse {
  return isRecord(value) && typeof value.version === 'string' && typeof value.text === 'string';
}

function isConsentRecord(value: unknown): value is ConsentRecordResponse {
  return isRecord(value) && typeof value.accepted_version === 'string' && typeof value.accepted_at === 'string';
}

export interface ConsentApi {
  status(token: string): Promise<ConsentStatusResponse>;
  notice(): Promise<PrivacyNoticeResponse>;
  accept(token: string, version: string): Promise<ConsentRecordResponse>;
}

export class HttpConsentApi implements ConsentApi {
  constructor(private readonly client: ApiClient) {}

  async status(token: string): Promise<ConsentStatusResponse> {
    const value = await this.client.get<unknown>(ENDPOINTS.meConsent, { token });
    if (!isConsentStatus(value)) throw new ApiError('unexpected_body');
    return value;
  }

  async notice(): Promise<PrivacyNoticeResponse> {
    const value = await this.client.get<unknown>(ENDPOINTS.privacyNotice);
    if (!isNotice(value)) throw new ApiError('unexpected_body');
    return value;
  }

  async accept(token: string, version: string): Promise<ConsentRecordResponse> {
    const value = await this.client.post<unknown>(ENDPOINTS.acceptConsent, {
      token, body: { notice_version: version },
    });
    if (!isConsentRecord(value)) throw new ApiError('unexpected_body');
    return value;
  }
}
