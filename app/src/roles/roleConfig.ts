export type RoleKey = 'volunteer' | 'ah' | 'head' | 'admin' | 'fc' | 'fco';

/** Single mapping for all role display strings in the app. */
export const ROLE_LABELS: Record<RoleKey, string> = {
  volunteer: 'Volunteer',
  ah: 'AH',
  head: 'Head',
  admin: 'Admin',
  fc: 'FC',
  fco: 'FCO',
};

export type HomeActionKey =
  | 'myTasks'
  | 'openTasks'
  | 'createdTasks'
  | 'createTask'
  | 'verticalOverview'
  | 'team'
  | 'approvals'
  | 'settings'
  | 'notifications'
  | 'festivalOverview'
  | 'festivalHeads'
  | 'ahContacts'
  | 'announcements'
  | 'festivalTasks'
  | 'assignedFestivalTasks'
  | 'coordination'
  | 'escalations'
  | 'adminDashboard';

export interface HomeActionGroup {
  key: 'needs_action' | 'coordinate' | 'overview';
  title: string;
  actions: readonly HomeActionKey[];
}

export interface RoleHomeConfig {
  roleKey: RoleKey | null;
  label: string;
  actions: readonly HomeActionKey[];
  /** Optional grouped layout; FCO uses grouped actions on Home. */
  groups?: readonly HomeActionGroup[];
  unsupportedNote: string | null;
}

export const FCO_HOME_GROUPS: readonly HomeActionGroup[] = [
  {
    key: 'needs_action',
    title: 'Needs your action',
    actions: ['approvals', 'escalations'],
  },
  {
    key: 'coordinate',
    title: 'Coordinate',
    actions: ['festivalHeads', 'ahContacts', 'announcements', 'coordination'],
  },
  {
    key: 'overview',
    title: 'Overview',
    actions: ['festivalOverview', 'assignedFestivalTasks', 'notifications', 'settings'],
  },
];

const UNSUPPORTED_ROLE_NOTE =
  'Additional screens for this role are not in this version.';

export function normalizeRole(role: string): RoleKey | null {
  const key = role.trim().toLowerCase();
  if (
    key === 'volunteer' ||
    key === 'ah' ||
    key === 'head' ||
    key === 'admin' ||
    key === 'fc' ||
    key === 'fco'
  ) {
    return key;
  }
  return null;
}

export function getRoleHomeConfig(role: string): RoleHomeConfig {
  const roleKey = normalizeRole(role);
  if (roleKey === 'volunteer') {
    return {
      roleKey,
      label: ROLE_LABELS.volunteer,
      actions: ['myTasks', 'openTasks', 'announcements', 'notifications', 'settings'],
      unsupportedNote: null,
    };
  }
  if (roleKey === 'ah') {
    return {
      roleKey,
      label: ROLE_LABELS.ah,
      actions: ['createdTasks', 'createTask', 'approvals', 'team', 'announcements', 'notifications', 'settings'],
      unsupportedNote: null,
    };
  }
  if (roleKey === 'head') {
    return {
      roleKey,
      label: ROLE_LABELS.head,
      actions: ['verticalOverview', 'createTask', 'approvals', 'team', 'announcements', 'assignedFestivalTasks', 'notifications', 'settings'],
      unsupportedNote: null,
    };
  }
  if (roleKey === 'admin') {
    return {
      roleKey,
      label: ROLE_LABELS.admin,
      actions: ['adminDashboard', 'announcements', 'notifications', 'settings'],
      unsupportedNote: UNSUPPORTED_ROLE_NOTE,
    };
  }
  if (roleKey === 'fc' || roleKey === 'fco') {
    return {
      roleKey,
      label: ROLE_LABELS[roleKey],
      actions: roleKey === 'fc'
        ? ['festivalOverview', 'festivalHeads', 'announcements', 'festivalTasks', 'notifications', 'settings']
        : ['festivalOverview', 'festivalHeads', 'ahContacts', 'coordination', 'approvals', 'escalations', 'announcements', 'assignedFestivalTasks', 'notifications', 'settings'],
      ...(roleKey === 'fco' ? { groups: FCO_HOME_GROUPS } : {}),
      unsupportedNote: UNSUPPORTED_ROLE_NOTE,
    };
  }
  return {
    roleKey: null,
    label: role,
    actions: ['notifications'],
    unsupportedNote: UNSUPPORTED_ROLE_NOTE,
  };
}

/** FC/FCO do not receive the legacy task or approval navigation in S5a. */
export function canNavigateLegacyWorkScreens(role: string): boolean {
  const roleKey = normalizeRole(role);
  return (
    roleKey !== null &&
    roleKey !== 'fc' &&
    roleKey !== 'fco'
  );
}
