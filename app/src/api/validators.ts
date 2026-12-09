import { Person } from './contract';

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
