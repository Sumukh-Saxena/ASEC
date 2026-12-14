import {
  AhContactsResponse,
  FestivalHeadsResponse,
  FestivalOverviewResponse,
  FestivalTaskAssigneesResponse,
  FestivalTask,
  FestivalTasksResponse,
  FestivalTaskResponse,
  FestivalAnnouncementsResponse,
  FestivalAnnouncementPublishResponse,
  Person,
} from './contract';

/**
 * Shared runtime shape helpers.
 *
 * All validators built on these helpers intentionally tolerate unknown extra
 * fields so additive backend changes never break older app builds.
 */
export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function isString(value: unknown): value is string {
  return typeof value === 'string';
}

export function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function isBoolean(value: unknown): value is boolean {
  return typeof value === 'boolean';
}

export function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string';
}

export function isNullableNumber(value: unknown): value is number | null {
  return value === null || isNumber(value);
}

export function isNumberArray(value: unknown): value is number[] {
  return Array.isArray(value) && value.every(isNumber);
}

export function hasRecordFields(
  value: unknown,
  keys: readonly string[],
  check: (field: unknown) => boolean,
): boolean {
  return isRecord(value) && keys.every((key) => check(value[key]));
}

export function isPerson(value: unknown): value is Person {
  if (!isRecord(value)) {
    return false;
  }
  return (
    isNumber(value.id) &&
    isString(value.name) &&
    isString(value.role) &&
    isNumberArray(value.vertical_ids) &&
    (value.phone === undefined || isString(value.phone))
  );
}

function isVerticalName(value: unknown): boolean {
  return (
    isRecord(value) &&
    isNumber(value.vertical_id) &&
    isString(value.name)
  );
}

export function isFestivalOverviewResponse(
  value: unknown,
): value is FestivalOverviewResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.verticals) &&
    value.verticals.every(
      (vertical) =>
        isRecord(vertical) &&
        isNumber(vertical.vertical_id) &&
        isString(vertical.name) &&
        Array.isArray(vertical.heads) &&
        vertical.heads.every(
          (head) =>
            isRecord(head) && isNumber(head.person_id) && isString(head.name),
        ) &&
        hasRecordFields(
          vertical.task_progress,
          ['total', 'completed', 'in_progress', 'not_started'],
          isNumber,
        ),
    )
  );
}

export function isFestivalHeadsResponse(
  value: unknown,
): value is FestivalHeadsResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.heads) &&
    value.heads.every(
      (head) =>
        isRecord(head) &&
        isNumber(head.person_id) &&
        isString(head.name) &&
        isString(head.phone) &&
        Array.isArray(head.verticals) &&
        head.verticals.every(isVerticalName),
    )
  );
}

export function isAhContactsResponse(
  value: unknown,
): value is AhContactsResponse {
  return (
    isRecord(value) &&
    isNumber(value.vertical_id) &&
    Array.isArray(value.ah_contacts) &&
    value.ah_contacts.every(
      (contact) =>
        isRecord(contact) &&
        isNumber(contact.person_id) &&
        isString(contact.name) &&
        isString(contact.phone),
    )
  );
}

export function isFestivalTaskAssigneesResponse(value: unknown): value is FestivalTaskAssigneesResponse {
  return isRecord(value) && Array.isArray(value.assignees) && value.assignees.every(
    (item) => isRecord(item) && isNumber(item.person_id) && isString(item.name) &&
      (item.role === 'Head' || item.role === 'FCO') && !('phone' in item),
  );
}

function isFestivalTask(value: unknown): value is FestivalTask {
  return isRecord(value) && isNumber(value.id) && isRecord(value.assigner) &&
    isNumber(value.assigner.person_id) && isString(value.assigner.name) &&
    isString(value.assigner.role) && isRecord(value.assignee) &&
    isNumber(value.assignee.person_id) && isString(value.assignee.name) &&
    isString(value.assignee.role) && isString(value.description) &&
    ['NOT_STARTED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED'].includes(String(value.status)) &&
    isNullableString(value.cancellation_reason) &&
    isNullableNumber(value.cancelled_by_person_id) && isNullableString(value.cancelled_at) &&
    isString(value.created_at) && isString(value.updated_at);
}

export function isFestivalTasksResponse(value: unknown): value is FestivalTasksResponse {
  return isRecord(value) && Array.isArray(value.festival_tasks) && value.festival_tasks.every(isFestivalTask);
}

export function isFestivalTaskResponse(value: unknown): value is FestivalTaskResponse {
  return isRecord(value) && isFestivalTask(value.festival_task);
}

function isAnnouncement(value: unknown): boolean {
  return isRecord(value) && isNumber(value.id) && isNumber(value.sender_person_id) &&
    isString(value.sender_name) && isString(value.content) &&
    isString(value.published_at) && isNumberArray(value.vertical_ids);
}

export function isFestivalAnnouncementsResponse(value: unknown): value is FestivalAnnouncementsResponse {
  return isRecord(value) && Array.isArray(value.announcements) && value.announcements.every(isAnnouncement);
}

export function isFestivalAnnouncementPublishResponse(value: unknown): value is FestivalAnnouncementPublishResponse {
  return isRecord(value) && isAnnouncement(value.announcement) && isNumber(value.notification_count);
}
