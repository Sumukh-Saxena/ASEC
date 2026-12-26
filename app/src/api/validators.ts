import {
  AhContactsResponse,
  ApprovalDecisionResponse,
  CoordinationTaskDetail,
  CoordinationTaskDetailResponse,
  CoordinationTrackingResponse,
  Escalation,
  EscalationListResponse,
  EscalationRaiseResponse,
  EscalationResponse,
  EscalationSummary,
  FestivalHeadsResponse,
  FestivalOverviewResponse,
  FestivalTaskAssigneesResponse,
  FestivalTask,
  FestivalTasksResponse,
  FestivalTaskResponse,
  FestivalAnnouncementsResponse,
  FestivalAnnouncementPublishResponse,
  NudgeResponse,
  Person,
  VerticalMembersResponse,
  VerticalVolunteersResponse,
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
    (value.phone === undefined || value.phone === null || isString(value.phone))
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

export function isVerticalMembersResponse(
  value: unknown,
): value is VerticalMembersResponse {
  return (
    isRecord(value) &&
    isNumber(value.vertical_id) &&
    Array.isArray(value.members) &&
    value.members.every(
      (member) =>
        isRecord(member) &&
        isNumber(member.person_id) &&
        isString(member.name) &&
        isString(member.role) &&
        isString(member.roll_number),
    )
  );
}

export function isVerticalVolunteersResponse(
  value: unknown,
): value is VerticalVolunteersResponse {
  return (
    isRecord(value) &&
    isNumber(value.vertical_id) &&
    Array.isArray(value.volunteers) &&
    value.volunteers.every(
      (volunteer) =>
        isRecord(volunteer) &&
        isNumber(volunteer.person_id) &&
        isString(volunteer.name) &&
        isNullableString(volunteer.phone),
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

export function isApprovalDecisionResponse(
  value: unknown,
): value is ApprovalDecisionResponse {
  return (
    isRecord(value) &&
    isNumber(value.request_id) &&
    isNumber(value.task_id) &&
    isString(value.decision) &&
    isNullableString(value.message) &&
    isNumber(value.decided_by) &&
    isString(value.decided_at) &&
    isBoolean(value.changed) &&
    isNumber(value.notified)
  );
}

function isCoordinationTaskDetail(value: unknown): value is CoordinationTaskDetail {
  return (
    isRecord(value) &&
    isNumber(value.task_id) &&
    isString(value.description) &&
    isNumber(value.source_vertical_id) &&
    isString(value.source_vertical_name) &&
    isNumber(value.responsible_vertical_id) &&
    isString(value.responsible_vertical_name) &&
    isRecord(value.creator) &&
    isString(value.creator.name) &&
    isString(value.creator.role) &&
    isString(value.approval_state) &&
    isRecord(value.work_status_counts) &&
    Array.isArray(value.state_history)
  );
}

export function isCoordinationTaskDetailResponse(
  value: unknown,
): value is CoordinationTaskDetailResponse {
  return isRecord(value) && isCoordinationTaskDetail(value.task);
}

export function isCoordinationTrackingResponse(
  value: unknown,
): value is CoordinationTrackingResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.pending_requests) &&
    value.pending_requests.every(
      (item) =>
        isRecord(item) &&
        isNumber(item.request_id) &&
        isNumber(item.task_id) &&
        isNumber(item.requester_person_id) &&
        isString(item.requester_name) &&
        isNullableString(item.request_message) &&
        isNumber(item.source_vertical_id) &&
        isString(item.source_vertical_name) &&
        isNumber(item.responsible_vertical_id) &&
        isString(item.responsible_vertical_name) &&
        isString(item.task_description) &&
        isString(item.created_at) &&
        isNumber(item.elapsed_seconds) &&
        isBoolean(item.stale),
    ) &&
    Array.isArray(value.decided_requests) &&
    value.decided_requests.every(
      (item) =>
        isRecord(item) &&
        isNumber(item.request_id) &&
        isNumber(item.task_id) &&
        isString(item.decision) &&
        isNullableString(item.decision_message) &&
        isNumber(item.decider_person_id) &&
        isString(item.decider_name) &&
        isString(item.decider_role) &&
        isString(item.decided_at),
    ) &&
    Array.isArray(value.outstanding_tasks) &&
    value.outstanding_tasks.every(
      (item) =>
        isRecord(item) &&
        isNumber(item.task_id) &&
        isString(item.description) &&
        isNumber(item.source_vertical_id) &&
        isString(item.source_vertical_name) &&
        isNumber(item.responsible_vertical_id) &&
        isString(item.responsible_vertical_name) &&
        isString(item.approval_state) &&
        isString(item.assignment_mode) &&
        (item.people_needed === null || isNumber(item.people_needed)) &&
        isBoolean(item.people_needed_unlimited) &&
        isNumber(item.accepted_count) &&
        isNumber(item.completed_count) &&
        isString(item.created_at) &&
        isNumber(item.elapsed_seconds),
    )
  );
}

const NUDGE_ITEM_TYPES = ['APPROVAL_REQUEST', 'TASK'];

export function isNudgeResponse(value: unknown): value is NudgeResponse {
  return (
    isRecord(value) &&
    NUDGE_ITEM_TYPES.includes(String(value.item_type)) &&
    isNumber(value.item_id) &&
    isNumberArray(value.nudged_person_ids) &&
    isNumberArray(value.skipped_person_ids) &&
    isNumber(value.notified)
  );
}

const ESCALATION_STATUSES = [
  'ESCALATED_TO_FCO',
  'RECEIVED',
  'UNDER_REVIEW',
  'COORDINATION_IN_PROGRESS',
  'RESOLVED',
];

export function isEscalationSummary(
  value: unknown,
): value is EscalationSummary {
  return (
    isRecord(value) &&
    isNumber(value.id) &&
    isString(value.title) &&
    isNullableString(value.description) &&
    ESCALATION_STATUSES.includes(String(value.status)) &&
    isString(value.raised_at) &&
    isString(value.updated_at)
  );
}

function isEscalationAction(value: unknown): boolean {
  return (
    isRecord(value) &&
    isNumber(value.id) &&
    isString(value.action_type) &&
    (value.old_status === null || isString(value.old_status)) &&
    (value.new_status === null || isString(value.new_status)) &&
    isNullableString(value.details) &&
    isNumber(value.actor_person_id) &&
    isString(value.actor_name) &&
    isString(value.actor_role) &&
    isString(value.acted_at)
  );
}

function isEscalationHistoryEntry(value: unknown): boolean {
  return (
    isRecord(value) &&
    isNumber(value.id) &&
    isString(value.field_name) &&
    isNullableString(value.old_value) &&
    isNullableString(value.new_value) &&
    isString(value.changed_at) &&
    isNullableString(value.actor_role)
  );
}

function isEscalationTask(value: unknown): boolean {
  return (
    isRecord(value) &&
    isNumber(value.id) &&
    isString(value.description) &&
    isString(value.task_type) &&
    isString(value.approval_state) &&
    isString(value.cancellation) &&
    isString(value.created_at) &&
    isNumber(value.source_vertical_id) &&
    isString(value.source_vertical_name) &&
    isNumber(value.responsible_vertical_id) &&
    isString(value.responsible_vertical_name) &&
    isNullableString(value.request_message)
  );
}

export function isEscalation(value: unknown): value is Escalation {
  return (
    isRecord(value) &&
    isNumber(value.id) &&
    isString(value.title) &&
    isNullableString(value.description) &&
    ESCALATION_STATUSES.includes(String(value.status)) &&
    isString(value.raised_at) &&
    isString(value.updated_at) &&
    (value.task === undefined || isEscalationTask(value.task)) &&
    (value.raised_by === undefined ||
      (isRecord(value.raised_by) &&
        isNumber(value.raised_by.person_id) &&
        isString(value.raised_by.name) &&
        isString(value.raised_by.role))) &&
    (value.handler_person_id === undefined ||
      isNullableNumber(value.handler_person_id)) &&
    (value.history === undefined ||
      (Array.isArray(value.history) &&
        value.history.every(isEscalationAction))) &&
    (value.task_history === undefined ||
      (Array.isArray(value.task_history) &&
        value.task_history.every(isEscalationHistoryEntry)))
  );
}

export function isEscalationListResponse(
  value: unknown,
): value is EscalationListResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.escalations) &&
    value.escalations.every(isEscalation)
  );
}

export function isEscalationResponse(value: unknown): value is EscalationResponse {
  return isRecord(value) && isEscalation(value.escalation);
}

export function isEscalationRaiseResponse(
  value: unknown,
): value is EscalationRaiseResponse {
  return (
    isRecord(value) &&
    isEscalation(value.escalation) &&
    isNumber(value.notified)
  );
}
