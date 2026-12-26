import { ApiClient } from '../api/client';
import {
  AdminDashboardResponse,
  AhDashboardResponse,
  ApprovalDecisionRequest,
  ApprovalDecisionResponse,
  ApprovalRequest,
  ApprovalResponse,
  ApprovalsResponse,
  approvalDecisionPath,
  approvalPath,
  AssigneeView,
  DashboardHeadResponse,
  ENDPOINTS,
  Endpoint,
  ManagerResponse,
  TaskProgress,
  VerticalAhListResponse,
  VerticalHeadListResponse,
  VerticalListResponse,
  verticalAhsPath,
  verticalHeadsPath,
  VolunteerDashboardResponse,
} from '../api/contract';
import { ApiError } from '../api/errors';
import {
  hasRecordFields,
  isApprovalDecisionResponse,
  isBoolean,
  isEscalationSummary,
  isNullableNumber,
  isNullableString,
  isNumber,
  isPerson,
  isRecord,
  isString,
} from '../api/validators';
import { isNotificationItem } from '../notifications/notificationsApi';
import { isTask } from '../tasks/tasksApi';

function isAssigneeView(value: unknown): value is AssigneeView {
  return (
    isRecord(value) &&
    isPerson(value.person) &&
    isString(value.agreement) &&
    isString(value.work_status) &&
    isBoolean(value.cancelled)
  );
}

function isTaskProgress(value: unknown): value is TaskProgress {
  return (
    isRecord(value) &&
    isTask(value.task) &&
    Array.isArray(value.assignees) &&
    value.assignees.every(isAssigneeView)
  );
}

function isApprovalRequest(value: unknown): value is ApprovalRequest {
  return (
    isRecord(value) &&
    isNumber(value.request_id) &&
    isNumber(value.task_id) &&
    isNumber(value.requester_person_id) &&
    isString(value.requester_name) &&
    isNullableString(value.request_message) &&
    isNumber(value.responsible_vertical_id) &&
    isString(value.responsible_vertical_name) &&
    isNumber(value.source_vertical_id) &&
    isString(value.source_vertical_name) &&
    isString(value.task_description) &&
    isString(value.task_type) &&
    isString(value.assignment_mode) &&
    isNullableNumber(value.people_needed) &&
    isBoolean(value.people_needed_unlimited) &&
    isString(value.created_at) &&
    (value.elapsed_seconds === undefined || isNumber(value.elapsed_seconds)) &&
    (value.stale === undefined || isBoolean(value.stale)) &&
    isNullableString(value.decision) &&
    isNullableString(value.decision_message) &&
    (value.can_decide === undefined || isBoolean(value.can_decide)) &&
    (value.escalation === undefined ||
      value.escalation === null ||
      isEscalationSummary(value.escalation))
  );
}

function isVerticalListResponse(value: unknown): value is VerticalListResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.verticals) &&
    value.verticals.every(
      (item) => isRecord(item) && isNumber(item.id) && isString(item.name),
    )
  );
}

function isVerticalAhListResponse(
  value: unknown,
): value is VerticalAhListResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.ahs) &&
    value.ahs.every(
      (item) => isRecord(item) && isNumber(item.person_id) && isString(item.name),
    )
  );
}

function isVerticalHeadListResponse(
  value: unknown,
): value is VerticalHeadListResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.heads) &&
    value.heads.every(
      (item) => isRecord(item) && isNumber(item.person_id) && isString(item.name),
    )
  );
}

function isManagerResponse(value: unknown): value is ManagerResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.managers) &&
    value.managers.every(
      (item) =>
        isRecord(item) &&
        isNumber(item.vertical_id) &&
        isString(item.vertical_name) &&
        (item.manager === null || isPerson(item.manager)),
    )
  );
}

function isApprovalsResponse(value: unknown): value is ApprovalsResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.approvals) &&
    value.approvals.every(isApprovalRequest)
  );
}

function isApprovalResponse(value: unknown): value is ApprovalResponse {
  return isRecord(value) && isApprovalRequest(value.approval);
}

function isDashboardHeadResponse(
  value: unknown,
): value is DashboardHeadResponse {
  if (!isRecord(value)) {
    return false;
  }
  return (
    Array.isArray(value.review_queue) &&
    Array.isArray(value.tasks) &&
    value.tasks.every(isTaskProgress) &&
    Array.isArray(value.people) &&
    value.people.every(isPerson) &&
    Array.isArray(value.approvals) &&
    value.approvals.every(isApprovalRequest) &&
    Array.isArray(value.cross_vertical_tasks) &&
    value.cross_vertical_tasks.every(isTask) &&
    hasRecordFields(
      value.counts,
      ['review_queue', 'tasks', 'people', 'approvals', 'cross_vertical_tasks'],
      isNumber,
    ) &&
    hasRecordFields(
      value.attention,
      ['pending_review', 'approvals', 'active_tasks'],
      isNumber,
    ) &&
    hasRecordFields(
      value.has_more,
      ['review_queue', 'tasks', 'people', 'approvals', 'cross_vertical_tasks'],
      isBoolean,
    )
  );
}

export function isVolunteerDashboardResponse(
  value: unknown,
): value is VolunteerDashboardResponse {
  if (!isRecord(value)) {
    return false;
  }
  return (
    Array.isArray(value.tasks) &&
    value.tasks.every(isTask) &&
    Array.isArray(value.open_tasks) &&
    value.open_tasks.every(isTask) &&
    Array.isArray(value.notifications) &&
    value.notifications.every(isNotificationItem) &&
    hasRecordFields(value.counts, ['tasks', 'open_tasks', 'notifications'], isNumber) &&
    hasRecordFields(
      value.attention,
      ['unread_notifications', 'open_tasks', 'active_tasks'],
      isNumber,
    ) &&
    hasRecordFields(
      value.has_more,
      ['tasks', 'open_tasks', 'notifications'],
      isBoolean,
    )
  );
}

export function isAhDashboardResponse(
  value: unknown,
): value is AhDashboardResponse {
  if (!isRecord(value)) {
    return false;
  }
  return (
    Array.isArray(value.review_queue) &&
    Array.isArray(value.created_tasks) &&
    value.created_tasks.every(isTaskProgress) &&
    Array.isArray(value.volunteers) &&
    value.volunteers.every(isPerson) &&
    Array.isArray(value.approvals) &&
    hasRecordFields(
      value.counts,
      ['review_queue', 'created_tasks', 'volunteers', 'approvals'],
      isNumber,
    ) &&
    hasRecordFields(
      value.attention,
      ['pending_review', 'approvals', 'active_created_tasks'],
      isNumber,
    ) &&
    hasRecordFields(
      value.has_more,
      ['review_queue', 'created_tasks', 'volunteers', 'approvals'],
      isBoolean,
    )
  );
}

function isNumberMap(value: unknown): value is Record<string, number> {
  return isRecord(value) && Object.values(value).every(isNumber);
}

function isAdminDashboardResponse(
  value: unknown,
): value is AdminDashboardResponse {
  if (!isRecord(value)) {
    return false;
  }
  return (
    hasRecordFields(
      value.messages,
      ['total', 'last_24h', 'unknown_sender_last_24h'],
      isNumber,
    ) &&
    isNumberMap(value.buckets) &&
    hasRecordFields(
      value.relevance,
      ['relevant', 'irrelevant', 'failed', 'unclassified'],
      isNumber,
    ) &&
    hasRecordFields(
      value.proposals,
      ['pending_review', 'accepted', 'rejected'],
      isNumber,
    ) &&
    isRecord(value.tasks) &&
    isNumber(value.tasks.total) &&
    isNumberMap(value.tasks.by_status) &&
    Array.isArray(value.tasks.by_vertical) &&
    value.tasks.by_vertical.every(
      (item) =>
        isRecord(item) &&
        isNumber(item.vertical_id) &&
        isNumber(item.total) &&
        isNumberMap(item.by_status),
    ) &&
    hasRecordFields(
      value.notifications,
      ['pending', 'delivered', 'retrying', 'exhausted', 'no_endpoint'],
      isNumber,
    ) &&
    isRecord(value.backlog) &&
    isNumber(value.backlog.unprocessed_buckets) &&
    isNullableNumber(value.backlog.oldest_age_seconds) &&
    hasRecordFields(value.otp, ['failed_last_24h'], isNumber) &&
    hasRecordFields(
      value.system,
      ['processing_paused', 'delivery_paused'],
      isBoolean,
    )
  );
}

export interface DashboardApi {
  volunteer(token: string): Promise<VolunteerDashboardResponse>;
  ah(token: string): Promise<AhDashboardResponse>;
  admin(token: string): Promise<AdminDashboardResponse>;
  verticals(token: string): Promise<VerticalListResponse>;
  ahs(token: string, verticalId: number): Promise<VerticalAhListResponse>;
  heads(token: string, verticalId: number): Promise<VerticalHeadListResponse>;
  approvals(token: string): Promise<ApprovalsResponse>;
  approval(token: string, requestId: number): Promise<ApprovalResponse>;
  decideApproval(
    token: string,
    requestId: number,
    body: ApprovalDecisionRequest,
    idempotencyKey: string,
  ): Promise<ApprovalDecisionResponse>;
  head(token: string): Promise<DashboardHeadResponse>;
  manager(token: string): Promise<ManagerResponse>;
}

export class HttpDashboardApi implements DashboardApi {
  constructor(private readonly client: ApiClient) {}

  async volunteer(token: string): Promise<VolunteerDashboardResponse> {
    const response = await this.client.get<unknown>(
      ENDPOINTS.volunteerDashboard,
      { token },
    );
    if (!isVolunteerDashboardResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async ah(token: string): Promise<AhDashboardResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.ahDashboard, {
      token,
    });
    if (!isAhDashboardResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async admin(token: string): Promise<AdminDashboardResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.adminDashboard, {
      token,
    });
    if (!isAdminDashboardResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async verticals(token: string): Promise<VerticalListResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.verticals, { token });
    if (!isVerticalListResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async ahs(token: string, verticalId: number): Promise<VerticalAhListResponse> {
    const endpoint = {
      ...ENDPOINTS.verticalAhs,
      path: verticalAhsPath(verticalId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isVerticalAhListResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async heads(token: string, verticalId: number): Promise<VerticalHeadListResponse> {
    const endpoint = {
      ...ENDPOINTS.verticalHeads,
      path: verticalHeadsPath(verticalId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isVerticalHeadListResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async approvals(token: string): Promise<ApprovalsResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.approvalList, { token });
    if (!isApprovalsResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async approval(token: string, requestId: number): Promise<ApprovalResponse> {
    const endpoint = {
      ...ENDPOINTS.approvalRead,
      path: approvalPath(requestId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isApprovalResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async decideApproval(
    token: string,
    requestId: number,
    body: ApprovalDecisionRequest,
    idempotencyKey: string,
  ): Promise<ApprovalDecisionResponse> {
    const endpoint = {
      ...ENDPOINTS.approvalDecision,
      path: approvalDecisionPath(requestId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      body,
      idempotencyKey,
    });
    if (!isApprovalDecisionResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async head(token: string): Promise<DashboardHeadResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.headDashboard, {
      token,
    });
    if (!isDashboardHeadResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async manager(token: string): Promise<ManagerResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.meManager, {
      token,
    });
    if (!isManagerResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }
}
