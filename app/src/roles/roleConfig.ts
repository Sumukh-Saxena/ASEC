export type RoleKey = 'volunteer' | 'ah' | 'head' | 'admin';

/** Single mapping for all role display strings in the app. */
export const ROLE_LABELS: Record<RoleKey, string> = {
  volunteer: 'Volunteer',
  ah: 'AH',
  head: 'Head',
  admin: 'Admin',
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
  | 'notifications';

export interface RoleHomeConfig {
  roleKey: RoleKey | null;
  label: string;
  actions: readonly HomeActionKey[];
  unsupportedNote: string | null;
}

const UNSUPPORTED_ROLE_NOTE =
  'Additional screens for this role are not in this version.';

export function normalizeRole(role: string): RoleKey | null {
  const key = role.trim().toLowerCase();
  if (
    key === 'volunteer' ||
    key === 'ah' ||
    key === 'head' ||
    key === 'admin'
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
      actions: ['myTasks', 'openTasks', 'notifications', 'settings'],
      unsupportedNote: null,
    };
  }
  if (roleKey === 'ah') {
    return {
      roleKey,
      label: ROLE_LABELS.ah,
      actions: ['createdTasks', 'createTask', 'approvals', 'team', 'notifications', 'settings'],
      unsupportedNote: null,
    };
  }
  if (roleKey === 'head') {
    return {
      roleKey,
      label: ROLE_LABELS.head,
      actions: ['verticalOverview', 'createTask', 'approvals', 'team', 'notifications', 'settings'],
      unsupportedNote: null,
    };
  }
  if (roleKey === 'admin') {
    return {
      roleKey,
      label: ROLE_LABELS.admin,
      actions: ['notifications', 'settings'],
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
