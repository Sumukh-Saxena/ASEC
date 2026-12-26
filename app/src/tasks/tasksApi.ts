import { ApiClient } from '../api/client';
import {
  CancelTaskResponse,
  ClaimTaskResponse,
  CreateTaskRequest,
  CreateTaskResponse,
  DeclineTaskRequest,
  DeclineTaskResponse,
  ENDPOINTS,
  Endpoint,
  MyAssignment,
  Person,
  ReassignTaskRequest,
  ReassignTaskResponse,
  TaskAgreementResponse,
  TaskEditRequest,
  TaskEditResponse,
  TaskItem,
  TaskProgress,
  TaskResponse,
  TaskScope,
  TaskStatusResponse,
  TasksResponse,
  VerticalMembersResponse,
  taskAgreementPath,
  taskCancelPath,
  taskClaimsPath,
  taskDeclinePath,
  taskPath,
  taskReassignPath,
  taskStatusPath,
  tasksPath,
  verticalMembersPath,
} from '../api/contract';
import { ApiError } from '../api/errors';
import {
  isBoolean,
  isEscalationSummary,
  isNullableNumber,
  isNumber,
  isPerson,
  isRecord,
  isString,
  isVerticalMembersResponse,
} from '../api/validators';
import { DelegationsApi, HttpDelegationsApi } from './delegationsApi';

export function isMyAssignment(value: unknown): value is MyAssignment {
  return (
    isRecord(value) &&
    isString(value.agreement) &&
    isString(value.work_status) &&
    (value.assigned_by === undefined || (isRecord(value.assigned_by) &&
      isNumber(value.assigned_by.person_id) && isString(value.assigned_by.name) &&
      isString(value.assigned_by.role)))
  );
}

export function isTask(value: unknown): value is TaskItem {
  if (!isRecord(value)) {
    return false;
  }
  const hasValidMyAssignment =
    value.my_assignment === undefined ||
    value.my_assignment === null ||
    isMyAssignment(value.my_assignment);
  const hasValidEscalation =
    value.escalation === undefined ||
    value.escalation === null ||
    isEscalationSummary(value.escalation);
  return (
    isNumber(value.id) &&
    isNullableNumber(value.proposal_id) &&
    isString(value.origin) &&
    isString(value.task_type) &&
    isNullableNumber(value.source_vertical_id) &&
    isNullableNumber(value.responsible_vertical_id) &&
    isNumber(value.creator_id) &&
    isString(value.creator_role) &&
    isString(value.description) &&
    isString(value.assignment_mode) &&
    isNullableNumber(value.people_needed) &&
    isBoolean(value.people_needed_unlimited) &&
    isString(value.cancellation) &&
    isNumber(value.version) &&
    isNumber(value.accepted_count) &&
    isNumber(value.completed_count) &&
    (value.approval_state === undefined || isString(value.approval_state)) &&
    (value.approval_request_id === undefined || isNullableNumber(value.approval_request_id)) &&
    (value.declined === undefined || isBoolean(value.declined)) &&
    hasValidMyAssignment &&
    hasValidEscalation
  );
}

export function isTasksResponse(value: unknown): value is TasksResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.tasks) &&
    value.tasks.every(isTask) &&
    isNumber(value.limit) &&
    isNumber(value.offset)
  );
}

export function isTaskResponse(value: unknown): value is TaskResponse {
  return isRecord(value) && isTask(value.task);
}

function isClaimTaskResponse(value: unknown): value is ClaimTaskResponse {
  return (
    isRecord(value) &&
    isNumber(value.task_id) &&
    isNumber(value.assignment_id)
  );
}

function isTaskAgreementResponse(
  value: unknown,
): value is TaskAgreementResponse {
  return (
    isRecord(value) &&
    isNumber(value.task_id) &&
    isString(value.agreement)
  );
}

function isTaskStatusResponse(value: unknown): value is TaskStatusResponse {
  return (
    isRecord(value) &&
    isNumber(value.task_id) &&
    isString(value.work_status)
  );
}

function isCreateTaskResponse(value: unknown): value is CreateTaskResponse {
  return (
    isRecord(value) &&
    isString(value.approval_state) &&
    isTask(value.task)
  );
}

function isCancelTaskResponse(value: unknown): value is CancelTaskResponse {
  return (
    isRecord(value) &&
    isNumber(value.task_id) &&
    isBoolean(value.cancelled)
  );
}

function isDeclineTaskResponse(value: unknown): value is DeclineTaskResponse {
  return (
    isRecord(value) &&
    isNumber(value.task_id) &&
    isBoolean(value.declined) &&
    isNullableNumber(value.escalation_id)
  );
}

export interface AllowedTaskActions {
  canAccept: boolean;
  canDeny: boolean;
  canClaim: boolean;
  canStart: boolean;
  canComplete: boolean;
}

export function allowedTaskActions(task: TaskItem): AllowedTaskActions {
  if (task.cancellation !== 'ACTIVE') {
    return {
      canAccept: false,
      canDeny: false,
      canClaim: false,
      canStart: false,
      canComplete: false,
    };
  }
  const assignment = task.my_assignment ?? null;
  const hasCapacity =
    task.people_needed_unlimited ||
    task.people_needed === null ||
    task.accepted_count < task.people_needed;
  const canClaim =
    task.assignment_mode === 'OPEN' && assignment === null && hasCapacity;
  const canAccept = assignment?.agreement === 'AWAITING';
  const canDeny = assignment?.agreement === 'AWAITING';
  const canStart =
    assignment?.agreement === 'ACCEPTED' &&
    assignment.work_status === 'NOT_STARTED';
  const canComplete =
    assignment?.agreement === 'ACCEPTED' &&
    assignment.work_status === 'IN_PROGRESS';

  return { canAccept, canDeny, canClaim, canStart, canComplete };
}

/**
 * Mirrors the server's `_require_task_owner` (FR-TSK-16): Admin, the creator,
 * or a Head who belongs to the task's responsible vertical. Only for deciding
 * whether to offer editing controls; the backend still decides every request.
 */
export function canManageTask(me: Person | null, task: TaskItem): boolean {
  if (me === null || task.cancellation !== 'ACTIVE' ||
    task.approval_state === 'PENDING' || task.approval_state === 'DENIED') {
    return false;
  }
  const role = me.role.trim().toLowerCase();
  if (role === 'admin') {
    return true;
  }
  if (me.id === task.creator_id) {
    return true;
  }
  return (
    role === 'head' && !['fc', 'fco'].includes(task.creator_role.trim().toLowerCase()) &&
    task.responsible_vertical_id !== null && me.vertical_ids.includes(task.responsible_vertical_id)
  );
}

/**
 * Mirrors the server's Head-decline rules for a Head-created cross-vertical
 * task: the signed-in person must be a Head of the responsible vertical, the
 * creator must be a Head, no assignee may have accepted work yet, and the task
 * must still be live. Only decides whether to offer the control; the backend
 * re-checks every request.
 */
export function canDeclineHeadTask(me: Person | null, task: TaskItem): boolean {
  if (me === null || task.cancellation !== 'ACTIVE') {
    return false;
  }
  if (
    task.task_type !== 'CROSS_VERTICAL' ||
    task.source_vertical_id === task.responsible_vertical_id ||
    task.creator_role.trim().toLowerCase() !== 'head'
  ) {
    return false;
  }
  if (me.role.trim().toLowerCase() !== 'head') {
    return false;
  }
  return (
    task.responsible_vertical_id !== null && me.vertical_ids.includes(task.responsible_vertical_id) &&
    task.accepted_count === 0
  );
}

export interface TasksApi {
  delegations?: DelegationsApi;
  createdProgress?(token: string, taskId: number): Promise<TaskProgress>;
  list(
    token: string,
    params?: { limit?: number; offset?: number; scope?: TaskScope },
  ): Promise<TasksResponse>;
  get(token: string, taskId: number, scope?: TaskScope): Promise<TaskResponse>;
  claim(
    token: string,
    taskId: number,
    idempotencyKey: string,
  ): Promise<ClaimTaskResponse>;
  setAgreement(
    token: string,
    taskId: number,
    agreement: 'ACCEPTED' | 'DENIED',
    idempotencyKey: string,
  ): Promise<TaskAgreementResponse>;
  updateStatus(
    token: string,
    taskId: number,
    status: 'IN_PROGRESS' | 'COMPLETED',
    idempotencyKey: string,
  ): Promise<TaskStatusResponse>;
  create(
    token: string,
    body: CreateTaskRequest,
    idempotencyKey: string,
  ): Promise<CreateTaskResponse>;
  cancel(
    token: string,
    taskId: number,
    reason: string,
    idempotencyKey: string,
  ): Promise<CancelTaskResponse>;
  decline(
    token: string,
    taskId: number,
    body: DeclineTaskRequest,
    idempotencyKey: string,
  ): Promise<DeclineTaskResponse>;
  edit(
    token: string,
    taskId: number,
    body: TaskEditRequest,
    idempotencyKey: string,
  ): Promise<TaskEditResponse>;
  reassign(
    token: string,
    taskId: number,
    body: ReassignTaskRequest,
    idempotencyKey: string,
  ): Promise<ReassignTaskResponse>;
  verticalMembers?(
    token: string,
    verticalId: number,
  ): Promise<VerticalMembersResponse>;
}

export class HttpTasksApi implements TasksApi {
  readonly delegations: DelegationsApi;

  constructor(private readonly client: ApiClient) {
    this.delegations = new HttpDelegationsApi(client);
  }

  async createdProgress(token: string, taskId: number): Promise<TaskProgress> {
    const endpoint = { ...ENDPOINTS.taskDetail, path: `${taskPath(taskId)}?scope=created` } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isRecord(response) || !isTask(response.task) || !Array.isArray(response.assignees) ||
      !response.assignees.every((item) => isRecord(item) && isPerson(item.person) &&
        isString(item.agreement) && isString(item.work_status) && isBoolean(item.cancelled))) {
      throw new ApiError('unexpected_body');
    }
    return { task: response.task, assignees: response.assignees };
  }

  async verticalMembers(
    token: string,
    verticalId: number,
  ): Promise<VerticalMembersResponse> {
    const endpoint = {
      ...ENDPOINTS.verticalMembers,
      path: verticalMembersPath(verticalId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isVerticalMembersResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async list(
    token: string,
    params?: { limit?: number; offset?: number; scope?: TaskScope },
  ): Promise<TasksResponse> {
    const endpoint = {
      ...ENDPOINTS.tasks,
      path: tasksPath(params),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isTasksResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async get(token: string, taskId: number, scope?: TaskScope): Promise<TaskResponse> {
    const endpoint = {
      ...ENDPOINTS.taskDetail,
      path: `${taskPath(taskId)}${scope ? `?scope=${scope}` : ''}`,
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async claim(
    token: string,
    taskId: number,
    idempotencyKey: string,
  ): Promise<ClaimTaskResponse> {
    const endpoint = {
      ...ENDPOINTS.claimTask,
      path: taskClaimsPath(taskId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      idempotencyKey,
    });
    if (!isClaimTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async setAgreement(
    token: string,
    taskId: number,
    agreement: 'ACCEPTED' | 'DENIED',
    idempotencyKey: string,
  ): Promise<TaskAgreementResponse> {
    const endpoint = {
      ...ENDPOINTS.setTaskAgreement,
      path: taskAgreementPath(taskId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      idempotencyKey,
      body: { agreement },
    });
    if (!isTaskAgreementResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async updateStatus(
    token: string,
    taskId: number,
    status: 'IN_PROGRESS' | 'COMPLETED',
    idempotencyKey: string,
  ): Promise<TaskStatusResponse> {
    const endpoint = {
      ...ENDPOINTS.updateTaskStatus,
      path: taskStatusPath(taskId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      idempotencyKey,
      body: { status },
    });
    if (!isTaskStatusResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async create(
    token: string,
    body: CreateTaskRequest,
    idempotencyKey: string,
  ): Promise<CreateTaskResponse> {
    const response = await this.client.post<unknown>(ENDPOINTS.createTask, {
      token,
      idempotencyKey,
      body,
    });
    if (!isCreateTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async cancel(
    token: string,
    taskId: number,
    reason: string,
    idempotencyKey: string,
  ): Promise<CancelTaskResponse> {
    const endpoint = {
      ...ENDPOINTS.cancelTask,
      path: taskCancelPath(taskId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      idempotencyKey,
      body: { reason },
    });
    if (!isCancelTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async decline(
    token: string,
    taskId: number,
    body: DeclineTaskRequest,
    idempotencyKey: string,
  ): Promise<DeclineTaskResponse> {
    const endpoint = {
      ...ENDPOINTS.declineTask,
      path: taskDeclinePath(taskId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      idempotencyKey,
      body,
    });
    if (!isDeclineTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async edit(
    token: string,
    taskId: number,
    body: TaskEditRequest,
    idempotencyKey: string,
  ): Promise<TaskEditResponse> {
    const endpoint = {
      ...ENDPOINTS.editTask,
      path: taskPath(taskId),
    } as Endpoint;
    const response = await this.client.request<unknown>(endpoint, {
      token,
      idempotencyKey,
      body,
    });
    if (!isTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async reassign(
    token: string,
    taskId: number,
    body: ReassignTaskRequest,
    idempotencyKey: string,
  ): Promise<ReassignTaskResponse> {
    const endpoint = {
      ...ENDPOINTS.reassignTask,
      path: taskReassignPath(taskId),
    } as Endpoint;
    const response = await this.client.request<unknown>(endpoint, {
      token,
      idempotencyKey,
      body,
    });
    if (!isTaskResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }
}
