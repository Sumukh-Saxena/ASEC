import { ApiClient } from '../api/client';
import {
  AhContactsResponse,
  ENDPOINTS,
  Endpoint,
  FestivalHeadsResponse,
  FestivalOverviewResponse,
  verticalAhContactsPath,
} from '../api/contract';
import { ApiError } from '../api/errors';
import {
  isAhContactsResponse,
  isFestivalHeadsResponse,
  isFestivalOverviewResponse,
} from '../api/validators';

export interface FestivalApi {
  overview(token: string): Promise<FestivalOverviewResponse>;
  heads(token: string): Promise<FestivalHeadsResponse>;
  ahContacts(token: string, verticalId: number): Promise<AhContactsResponse>;
}

export class HttpFestivalApi implements FestivalApi {
  constructor(private readonly client: ApiClient) {}

  async overview(token: string): Promise<FestivalOverviewResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.festivalOverview, {
      token,
    });
    if (!isFestivalOverviewResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async heads(token: string): Promise<FestivalHeadsResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.festivalHeads, {
      token,
    });
    if (!isFestivalHeadsResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async ahContacts(
    token: string,
    verticalId: number,
  ): Promise<AhContactsResponse> {
    const endpoint = {
      ...ENDPOINTS.verticalAhContacts,
      path: verticalAhContactsPath(verticalId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isAhContactsResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }
}
