import { ApiClient } from './api/client';
import {
  ENDPOINTS,
  Endpoint,
  PersonTasksResponse,
  personTasksPath,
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
    isRecord(value.vertical) &&
    isNumber(value.vertical.id) &&
    isString(value.vertical.name) &&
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

export interface TeamApi {
  overview(token: string): Promise<TeamResponse>;
  members(token: string, ahPersonId: number): Promise<TeamResponse>;
  tasks(token: string, personId: number): Promise<PersonTasksResponse>;
}

export class HttpTeamApi implements TeamApi {
  constructor(private readonly client: ApiClient) {}

  private async read(endpoint: Endpoint, token: string): Promise<TeamResponse> {
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!valid(response)) throw new ApiError('unexpected_body');
    return response;
  }

  overview(token: string): Promise<TeamResponse> { return this.read(ENDPOINTS.team, token); }

  members(token: string, ahPersonId: number): Promise<TeamResponse> {
    return this.read({ ...ENDPOINTS.teamMembers, path: `/team/${ahPersonId}/members` } as unknown as Endpoint, token);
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
}
