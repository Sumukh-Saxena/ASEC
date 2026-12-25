import { ApiClient } from '../api/client';
import {
  AhContactsResponse,
  ENDPOINTS,
  Endpoint,
  FestivalHeadsResponse,
  FestivalOverviewResponse,
  FestivalTaskAssigneesResponse,
  FestivalTasksResponse,
  FestivalTaskResponse,
  FestivalTaskCreateRequest,
  FestivalTaskStatusRequest,
  FestivalTaskCancelRequest,
  FestivalAnnouncementPublishRequest,
  FestivalAnnouncementPublishResponse,
  FestivalAnnouncementsResponse,
  VerticalVolunteersResponse,
  festivalTaskCancelPath,
  festivalTaskStatusPath,
  verticalAhContactsPath,
  verticalVolunteersPath,
} from '../api/contract';
import { ApiError } from '../api/errors';
import {
  isAhContactsResponse,
  isFestivalHeadsResponse,
  isFestivalOverviewResponse,
  isFestivalTaskAssigneesResponse,
  isFestivalTasksResponse,
  isFestivalTaskResponse,
  isFestivalAnnouncementPublishResponse,
  isFestivalAnnouncementsResponse,
  isVerticalVolunteersResponse,
} from '../api/validators';

export interface FestivalApi {
  overview(token: string): Promise<FestivalOverviewResponse>;
  heads(token: string): Promise<FestivalHeadsResponse>;
  ahContacts(token: string, verticalId: number): Promise<AhContactsResponse>;
  verticalVolunteers?(
    token: string,
    verticalId: number,
  ): Promise<VerticalVolunteersResponse>;
  taskAssignees(token: string): Promise<FestivalTaskAssigneesResponse>;
  assignedTasksByMe(token: string): Promise<FestivalTasksResponse>;
  assignedTasksToMe(token: string): Promise<FestivalTasksResponse>;
  createTask(token: string, body: FestivalTaskCreateRequest, key: string): Promise<FestivalTaskResponse>;
  updateTaskStatus(token: string, taskId: number, body: FestivalTaskStatusRequest, key: string): Promise<FestivalTaskResponse>;
  cancelTask(token: string, taskId: number, body: FestivalTaskCancelRequest, key: string): Promise<FestivalTaskResponse>;
  publishAnnouncement(token: string, body: FestivalAnnouncementPublishRequest, key: string): Promise<FestivalAnnouncementPublishResponse>;
  announcementFeed(token: string): Promise<FestivalAnnouncementsResponse>;
  sentAnnouncements(token: string): Promise<FestivalAnnouncementsResponse>;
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

  async verticalVolunteers(
    token: string,
    verticalId: number,
  ): Promise<VerticalVolunteersResponse> {
    const endpoint = {
      ...ENDPOINTS.verticalVolunteers,
      path: verticalVolunteersPath(verticalId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isVerticalVolunteersResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async taskAssignees(token: string): Promise<FestivalTaskAssigneesResponse> {
    const response = await this.client.get<unknown>(
      ENDPOINTS.festivalTaskAssignees,
      { token },
    );
    if (!isFestivalTaskAssigneesResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async assignedTasksByMe(token: string): Promise<FestivalTasksResponse> {
    const response = await this.client.get<unknown>(
      ENDPOINTS.festivalTasksAssignedByMe,
      { token },
    );
    if (!isFestivalTasksResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async assignedTasksToMe(token: string): Promise<FestivalTasksResponse> {
    const response = await this.client.get<unknown>(
      ENDPOINTS.festivalTasksAssignedToMe,
      { token },
    );
    if (!isFestivalTasksResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async createTask(
    token: string,
    body: FestivalTaskCreateRequest,
    key: string,
  ): Promise<FestivalTaskResponse> {
    const response = await this.client.post<unknown>(
      ENDPOINTS.festivalTaskCreate,
      { token, body, idempotencyKey: key },
    );
    if (!isFestivalTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async updateTaskStatus(
    token: string,
    taskId: number,
    body: FestivalTaskStatusRequest,
    key: string,
  ): Promise<FestivalTaskResponse> {
    const endpoint = {
      ...ENDPOINTS.festivalTaskStatus,
      path: festivalTaskStatusPath(taskId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      body,
      idempotencyKey: key,
    });
    if (!isFestivalTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async cancelTask(
    token: string,
    taskId: number,
    body: FestivalTaskCancelRequest,
    key: string,
  ): Promise<FestivalTaskResponse> {
    const endpoint = {
      ...ENDPOINTS.festivalTaskCancel,
      path: festivalTaskCancelPath(taskId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      body,
      idempotencyKey: key,
    });
    if (!isFestivalTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async publishAnnouncement(
    token: string,
    body: FestivalAnnouncementPublishRequest,
    key: string,
  ): Promise<FestivalAnnouncementPublishResponse> {
    const response = await this.client.post<unknown>(
      ENDPOINTS.festivalAnnouncementPublish,
      { token, body, idempotencyKey: key },
    );
    if (!isFestivalAnnouncementPublishResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async announcementFeed(token: string): Promise<FestivalAnnouncementsResponse> {
    const response = await this.client.get<unknown>(
      ENDPOINTS.festivalAnnouncementFeed,
      { token },
    );
    if (!isFestivalAnnouncementsResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async sentAnnouncements(
    token: string,
  ): Promise<FestivalAnnouncementsResponse> {
    const response = await this.client.get<unknown>(
      ENDPOINTS.festivalAnnouncementSent,
      { token },
    );
    if (!isFestivalAnnouncementsResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }
}
