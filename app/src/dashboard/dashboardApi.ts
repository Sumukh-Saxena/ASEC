import { ApiClient } from '../api/client';
import {
  AhDashboardResponse,
  AssigneeView,
  ENDPOINTS,
  TaskProgress,
  VolunteerDashboardResponse,
} from '../api/contract';
import { ApiError } from '../api/errors';
import {
  hasRecordFields,
  isBoolean,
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

export interface DashboardApi {
  volunteer(token: string): Promise<VolunteerDashboardResponse>;
  ah(token: string): Promise<AhDashboardResponse>;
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
}
