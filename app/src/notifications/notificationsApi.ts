import { ApiClient } from '../api/client';
import {
  ENDPOINTS,
  Endpoint,
  MarkNotificationReadResponse,
  NotificationItem,
  NotificationsResponse,
  markNotificationReadPath,
  notificationsPath,
} from '../api/contract';
import { ApiError } from '../api/errors';
import {
  isBoolean,
  isNullableString,
  isNumber,
  isRecord,
  isString,
} from '../api/validators';

export function isNotificationItem(value: unknown): value is NotificationItem {
  if (!isRecord(value)) {
    return false;
  }
  return (
    isNumber(value.notification_id) &&
    isString(value.event_type) &&
    isString(value.title) &&
    isString(value.body) &&
    isNullableString(value.deep_link) &&
    isString(value.created_at) &&
    isNullableString(value.read_at)
  );
}

export function isNotificationsResponse(
  value: unknown,
): value is NotificationsResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.notifications) &&
    value.notifications.every(isNotificationItem)
  );
}

export function isMarkNotificationReadResponse(
  value: unknown,
): value is MarkNotificationReadResponse {
  return (
    isRecord(value) &&
    isNumber(value.notification_id) &&
    isBoolean(value.read)
  );
}

export interface NotificationsApi {
  list(token: string, unreadOnly?: boolean): Promise<NotificationsResponse>;
  markRead(
    token: string,
    notificationId: number,
    idempotencyKey: string,
  ): Promise<MarkNotificationReadResponse>;
}

export class HttpNotificationsApi implements NotificationsApi {
  constructor(private readonly client: ApiClient) {}

  async list(
    token: string,
    unreadOnly?: boolean,
  ): Promise<NotificationsResponse> {
    const endpoint = {
      ...ENDPOINTS.notifications,
      path: notificationsPath(unreadOnly),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isNotificationsResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async markRead(
    token: string,
    notificationId: number,
    idempotencyKey: string,
  ): Promise<MarkNotificationReadResponse> {
    const endpoint = {
      ...ENDPOINTS.markNotificationRead,
      path: markNotificationReadPath(notificationId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      idempotencyKey,
    });
    if (!isMarkNotificationReadResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }
}
