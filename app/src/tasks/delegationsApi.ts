import { ApiClient } from '../api/client';
import { DelegationCandidate, ENDPOINTS, Endpoint, TaskDelegation } from '../api/contract';
import { ApiError } from '../api/errors';
import { isBoolean, isNullableNumber, isNumber, isRecord, isString } from '../api/validators';

export type DelegationChange =
  | { type: 'agreement'; agreement: 'ACCEPTED' | 'DENIED' }
  | { type: 'status'; status: 'IN_PROGRESS' | 'COMPLETED' }
  | { type: 'cancel'; reason: string }
  | { type: 'reassign'; recipient_person_id: number };

export interface DelegationsApi {
  list(token: string, taskId: number): Promise<TaskDelegation[]>;
  candidates(token: string, taskId: number, parentId?: number): Promise<DelegationCandidate[]>;
  create(token: string, taskId: number, recipients: number[], key: string, parentId?: number): Promise<void>;
  change(token: string, id: number, change: DelegationChange, key: string): Promise<void>;
}

function isDelegation(item: unknown): item is TaskDelegation {
  return isRecord(item) && isNumber(item.id) && isNumber(item.task_id) &&
    isNullableNumber(item.parent_delegation_id) && isNumber(item.delegated_by_person_id) &&
    isNumber(item.delegated_to_person_id) && isString(item.delegated_by_name) &&
    isString(item.delegated_to_name) && isString(item.agreement) && isString(item.work_status) &&
    isBoolean(item.cancelled) && isNumber(item.active_child_count);
}

export class HttpDelegationsApi implements DelegationsApi {
  constructor(private readonly client: ApiClient) {}

  async list(token: string, taskId: number): Promise<TaskDelegation[]> {
    const endpoint = { ...ENDPOINTS.taskDelegations, path: `/tasks/${taskId}/delegations` } as Endpoint;
    const result = await this.client.get<unknown>(endpoint, { token });
    if (!isRecord(result) || !Array.isArray(result.delegations) || !result.delegations.every(isDelegation)) {
      throw new ApiError('unexpected_body');
    }
    return result.delegations;
  }

  async candidates(token: string, taskId: number, parentId?: number): Promise<DelegationCandidate[]> {
    const query = parentId ? `?source_delegation_id=${parentId}` : '';
    const endpoint = {
      ...ENDPOINTS.taskDelegationCandidates, path: `/tasks/${taskId}/delegations/candidates${query}`,
    } as Endpoint;
    const result = await this.client.get<unknown>(endpoint, { token });
    if (!isRecord(result) || !Array.isArray(result.candidates) ||
      !result.candidates.every((item) => isRecord(item) && isNumber(item.person_id) &&
        isString(item.name) && isString(item.role))) {
      throw new ApiError('unexpected_body');
    }
    return result.candidates;
  }

  async create(token: string, taskId: number, recipients: number[], key: string, parentId?: number): Promise<void> {
    const endpoint = { ...ENDPOINTS.createTaskDelegation, path: `/tasks/${taskId}/delegations` } as Endpoint;
    await this.client.post(endpoint, {
      token, idempotencyKey: key,
      body: { recipient_person_ids: recipients, source_delegation_id: parentId },
    });
  }

  async change(token: string, id: number, change: DelegationChange, key: string): Promise<void> {
    const definitions = {
      agreement: ENDPOINTS.delegationAgreement,
      status: ENDPOINTS.delegationStatus,
      cancel: ENDPOINTS.delegationCancel,
      reassign: ENDPOINTS.delegationReassign,
    };
    const { type, ...body } = change;
    const endpoint = { ...definitions[type], path: `/delegations/${id}/${type}` } as Endpoint;
    await this.client.post(endpoint, { token, idempotencyKey: key, body });
  }
}
