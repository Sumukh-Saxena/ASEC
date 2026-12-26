import { ApiClient } from './api/client';
import {
  AddVolunteerRequest,
  AddVolunteerResponse,
  ENDPOINTS,
  Endpoint,
  PersonTasksResponse,
  personTasksPath,
  RemoveVolunteerResponse,
  TeamResponse,
} from './api/contract';
import { ApiError } from './api/errors';
import { isNumber, isRecord, isString } from './api/validators';

function valid(value: unknown): value is TeamResponse {
  return isRecord(value) && Array.isArray(value.members) && value.members.every(
    (member) => isRecord(member) && isNumber(member.person_id) && isString(member.name) && isString(member.role),
  );
}

function isPersonTask(value: unknown): boolean {
  return (
    isRecord(value) &&
    isNumber(value.id) &&
    isString(value.description) &&
    isString(value.status) &&
    (value.vertical === null || (isRecord(value.vertical) &&
      isNumber(value.vertical.id) && isString(value.vertical.name))) &&
    isString(value.task_state) &&
    isString(value.assignment_status)
  );
}

function isPersonTasks(value: unknown): value is PersonTasksResponse {
  return (
    isRecord(value) &&
    isNumber(value.person_id) &&
    Array.isArray(value.tasks) &&
    value.tasks.every(isPersonTask)
  );
}

export interface LeaveRequestItem {
  id: number;
  person_id: number;
  person_name: string;
  vertical_id: number;
  vertical_name: string;
  manager_id: number;
  status: 'PENDING' | 'APPROVED' | 'DECLINED' | 'CLOSED';
  reason: string | null;
  requested_at: string;
  decided_by: number | null;
  decided_at: string | null;
  decision_note: string | null;
}

export interface TeamApi {
  overview(token: string, verticalId?: number): Promise<TeamResponse>;
  members(token: string, personId: number, verticalId?: number): Promise<TeamResponse>;
  tasks(token: string, personId: number): Promise<PersonTasksResponse>;
  addVolunteer?(token: string, body: AddVolunteerRequest): Promise<AddVolunteerResponse>;
  removeVolunteer?(token: string, personId: number, verticalId: number): Promise<RemoveVolunteerResponse>;
  listLeaveRequests?(token: string): Promise<{ leave_requests: LeaveRequestItem[] }>;
  createLeaveRequest?(token: string, verticalId: number, reason?: string): Promise<{ leave_request: LeaveRequestItem }>;
  decideLeaveRequest?(token: string, requestId: number, decision: 'APPROVED' | 'DECLINED', note?: string): Promise<{ leave_request: LeaveRequestItem }>;
}

export class HttpTeamApi implements TeamApi {
  constructor(private readonly client: ApiClient) {}

  private async read(endpoint: Endpoint, token: string): Promise<TeamResponse> {
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!valid(response)) throw new ApiError('unexpected_body');
    return response;
  }

  overview(token: string, verticalId?: number): Promise<TeamResponse> {
    const path = verticalId ? `/team?vertical_id=${verticalId}` : '/team';
    return this.read({ ...ENDPOINTS.team, path } as Endpoint, token);
  }

  members(token: string, personId: number, verticalId?: number): Promise<TeamResponse> {
    const query = verticalId ? `?vertical_id=${verticalId}` : '';
    const path = `/team/${personId}/members${query}`;
    return this.read({ ...ENDPOINTS.teamMembers, path } as Endpoint, token);
  }

  async tasks(token: string, personId: number): Promise<PersonTasksResponse> {
    const endpoint = {
      ...ENDPOINTS.teamPersonTasks,
      path: personTasksPath(personId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isPersonTasks(response)) throw new ApiError('unexpected_body');
    return response;
  }

  async addVolunteer(token: string, body: AddVolunteerRequest): Promise<AddVolunteerResponse> {
    const response = await this.client.post<unknown>(ENDPOINTS.addVolunteer, { token, body });
    if (!isRecord(response) || !isNumber(response.person_id) || !isString(response.name)) {
      throw new ApiError('unexpected_body');
    }
    return response as unknown as AddVolunteerResponse;
  }

  async removeVolunteer(token: string, personId: number, verticalId: number): Promise<RemoveVolunteerResponse> {
    const endpoint = {
      ...ENDPOINTS.removeVolunteer,
      path: `/team/volunteers/${personId}?vertical_id=${encodeURIComponent(String(verticalId))}`,
    } as unknown as Endpoint;
    const response = await this.client.request<unknown>(endpoint, { token });
    if (!isRecord(response) || !isNumber(response.person_id)) {
      throw new ApiError('unexpected_body');
    }
    return response as unknown as RemoveVolunteerResponse;
  }

  async listLeaveRequests(token: string): Promise<{ leave_requests: LeaveRequestItem[] }> {
    const response = await this.client.get<unknown>(ENDPOINTS.listLeaveRequests, { token });
    if (!isRecord(response) || !Array.isArray(response.leave_requests)) {
      throw new ApiError('unexpected_body');
    }
    return response as unknown as { leave_requests: LeaveRequestItem[] };
  }

  async createLeaveRequest(token: string, verticalId: number, reason?: string): Promise<{ leave_request: LeaveRequestItem }> {
    const response = await this.client.post<unknown>(ENDPOINTS.createLeaveRequest, {
      token,
      body: { vertical_id: verticalId, ...(reason ? { reason } : {}) },
    });
    if (!isRecord(response) || !isRecord(response.leave_request)) {
      throw new ApiError('unexpected_body');
    }
    return response as unknown as { leave_request: LeaveRequestItem };
  }

  async decideLeaveRequest(
    token: string,
    requestId: number,
    decision: 'APPROVED' | 'DECLINED',
    note?: string,
  ): Promise<{ leave_request: LeaveRequestItem }> {
    const endpoint = {
      ...ENDPOINTS.decideLeaveRequest,
      path: `/leave-requests/${requestId}/decision`,
    } as unknown as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      body: { decision, ...(note ? { note } : {}) },
    });
    if (!isRecord(response) || !isRecord(response.leave_request)) {
      throw new ApiError('unexpected_body');
    }
    return response as unknown as { leave_request: LeaveRequestItem };
  }
}
