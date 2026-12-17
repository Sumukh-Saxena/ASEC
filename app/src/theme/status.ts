import { EscalationStatus } from '../api/contract';
import { colors } from './tokens';

/**
 * One token-based status palette shared by approvals, coordination tracking
 * and escalation screens so the same state has the same label and colours.
 */
export type StatusKind =
  | 'pending'
  | 'stale'
  | 'approved'
  | 'denied'
  | 'open'
  | 'in_progress'
  | 'escalated'
  | 'received'
  | 'under_review'
  | 'coordination'
  | 'resolved';

export interface StatusTone {
  label: string;
  color: string;
  backgroundColor: string;
}

export const STATUS_TONES: Record<StatusKind, StatusTone> = {
  pending: {
    label: 'Pending',
    color: colors.warning,
    backgroundColor: colors.warningLight,
  },
  stale: {
    label: 'Stale',
    color: colors.destructive,
    backgroundColor: colors.destructiveLight,
  },
  approved: {
    label: 'Approved',
    color: colors.success,
    backgroundColor: colors.successLight,
  },
  denied: {
    label: 'Denied',
    color: colors.destructive,
    backgroundColor: colors.destructiveLight,
  },
  open: {
    label: 'Open',
    color: colors.primary,
    backgroundColor: colors.primaryLight,
  },
  in_progress: {
    label: 'In progress',
    color: colors.primary,
    backgroundColor: colors.primaryLight,
  },
  escalated: {
    label: 'Escalated to FCO',
    color: colors.warning,
    backgroundColor: colors.warningLight,
  },
  received: {
    label: 'Received',
    color: colors.primary,
    backgroundColor: colors.primaryLight,
  },
  under_review: {
    label: 'Under Review',
    color: colors.primary,
    backgroundColor: colors.primaryLight,
  },
  coordination: {
    label: 'Coordination in Progress',
    color: colors.primary,
    backgroundColor: colors.primaryLight,
  },
  resolved: {
    label: 'Resolved',
    color: colors.success,
    backgroundColor: colors.successLight,
  },
};

export function statusTone(kind: StatusKind): StatusTone {
  return STATUS_TONES[kind];
}

export function escalationStatusKind(status: EscalationStatus): StatusKind {
  switch (status) {
    case 'ESCALATED_TO_FCO':
      return 'escalated';
    case 'RECEIVED':
      return 'received';
    case 'UNDER_REVIEW':
      return 'under_review';
    case 'COORDINATION_IN_PROGRESS':
      return 'coordination';
    case 'RESOLVED':
      return 'resolved';
  }
}

export function approvalStatusKind(
  decision: string | null | undefined,
  stale: boolean | undefined,
): StatusKind {
  const normalized = (decision ?? '').trim().toUpperCase();
  if (normalized === 'APPROVED') {
    return 'approved';
  }
  if (normalized === 'DENIED') {
    return 'denied';
  }
  return stale === true ? 'stale' : 'pending';
}
