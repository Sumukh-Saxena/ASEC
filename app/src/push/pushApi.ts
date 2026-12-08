import { ApiClient } from '../api/client';
import {
  ENDPOINTS,
  Endpoint,
  PushEndpointResponse,
  pushEndpointPath,
} from '../api/contract';
import { ApiError } from '../api/errors';
import type { PushApi } from './pushController';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isPushEndpointResponse(
  value: unknown,
): value is PushEndpointResponse {
  return (
    isRecord(value) &&
    typeof value.endpoint_id === 'number' &&
    typeof value.active === 'boolean'
  );
}

/**
 * The real implementation of the two push-endpoint calls.
 *
 * The device token is a request body field only: it is never returned, logged
 * or stored by this module. Only the integer endpoint id leaves `register`.
 */
export class HttpPushApi implements PushApi {
  constructor(private readonly client: ApiClient) {}

  async register(sessionToken: string, deviceToken: string): Promise<number> {
    const response = await this.client.post<unknown>(
      ENDPOINTS.registerPushEndpoint,
      {
        token: sessionToken,
        body: { provider: 'FCM', token: deviceToken },
      },
    );
    if (!isPushEndpointResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response.endpoint_id;
  }

  async deactivate(
    sessionToken: string,
    endpointId: number,
  ): Promise<void> {
    const endpoint = {
      ...ENDPOINTS.deactivatePushEndpoint,
      path: pushEndpointPath(endpointId),
      // The contract declares the template path; the id is already validated
      // as a number here, so the expanded path is the same shape.
    } as Endpoint;
    const response = await this.client.request<unknown>(endpoint, {
      token: sessionToken,
    });
    if (response !== undefined && !isPushEndpointResponse(response)) {
      throw new ApiError('unexpected_body');
    }
  }
}
