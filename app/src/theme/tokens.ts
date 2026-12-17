/**
 * Shared design tokens for the ASEC app.
 *
 * Every value here already existed in the screens before this module was
 * introduced. Batch 1 only centralises those values so shared controls can use
 * them; non-button styling is left untouched until later batches.
 */
export const colors = {
  // Surfaces
  surface: '#ffffff',
  surfaceMuted: '#f9fafb',
  surfaceSubtle: '#f3f4f6',

  // Text
  textPrimary: '#111827',
  textSecondary: '#374151',
  textMuted: '#4b5563',
  textSubtle: '#6b7280',
  textInverse: '#ffffff',

  // Borders
  border: '#d1d5db',
  borderLight: '#e5e7eb',
  borderStrong: '#9ca3af',

  // Primary blue and its light tint
  primary: '#1d4ed8',
  primaryLight: '#eff6ff',

  // Neutral action surfaces from existing buttons and selected chips
  secondary: '#e5e7eb',
  neutral: '#1f2937',

  // Success
  success: '#166534',
  successLight: '#dcfce7',

  // Destructive
  destructive: '#b91c1c',
  destructiveDark: '#991b1b',
  destructiveDeep: '#7f1d1d',
  destructiveLight: '#fef2f2',
  destructiveLightStrong: '#fee2e2',

  // Warning
  warning: '#92400e',
  warningAccent: '#b45309',
  warningLight: '#fef3c7',
} as const;

export const radii = {
  md: 8,
  lg: 16,
} as const;

export const fontSizes = {
  xs: 12,
  sm: 13,
  md: 14,
  base: 15,
  lg: 16,
  xl: 17,
  '2xl': 18,
  '3xl': 20,
  '4xl': 22,
  '5xl': 24,
  '6xl': 26,
} as const;

export const fontWeights = {
  semibold: '600',
  bold: '700',
} as const;

export const spacing = {
  xs: 4,
  sm: 7,
  md: 8,
  lg: 10,
  xl: 12,
  '2xl': 14,
  '3xl': 16,
  '4xl': 20,
  '5xl': 24,
  '6xl': 32,
  '7xl': 40,
} as const;

export const opacity = {
  pressed: 0.85,
  disabled: 0.5,
} as const;

export const minTouchTarget = 44;
