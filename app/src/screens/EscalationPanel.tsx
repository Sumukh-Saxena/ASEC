import React, { useRef, useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';
import { newIdempotencyKey } from '../api/client';
import {
  CoordinationItemType,
  EscalationSummary,
  EscalationRaiseRequest,
  Person,
} from '../api/contract';
import { ApiError, isApiError } from '../api/errors';
import { Button } from '../components/Button';
import { CoordinationApi } from '../coordination/coordinationApi';
import {
  colors,
  fontSizes,
  fontWeights,
  radii,
  spacing,
} from '../theme/tokens';
import {
  ESCALATION_CONFLICT_MESSAGE,
  ESCALATION_DESCRIPTION_TOO_LONG,
  ESCALATION_TITLE_REQUIRED,
  ESCALATION_TITLE_TOO_LONG,
  messageForApiError,
} from './messages';

const MAX_TITLE_LENGTH = 120;
const MAX_DESCRIPTION_LENGTH = 1000;

export interface EscalationPanelProps {
  me?: Person | null;
  coordinationApi?: CoordinationApi;
  itemType: CoordinationItemType;
  itemId: number;
  crossVertical: boolean;
  live: boolean;
  escalation?: EscalationSummary | null;
  getToken: () => Promise<string | null>;
  onChanged: () => Promise<void> | void;
}

/**
 * Head/AH "Escalate to FCO" control and escalation status display.
 *
 * Eligibility is computed from the backend read model; the backend re-checks
 * role, involvement, item state and one-escalation-per-task on submit.
 */
export function EscalationPanel({
  me,
  coordinationApi,
  itemType,
  itemId,
  crossVertical,
  live,
  escalation,
  getToken,
  onChanged,
}: EscalationPanelProps) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlightRef = useRef(false);
  const keyRef = useRef<{ signature: string; key: string } | null>(null);

  const role = (me?.role ?? '').trim().toLowerCase();
  const canRaise =
    coordinationApi !== undefined &&
    (role === 'head' || role === 'ah') &&
    crossVertical &&
    live &&
    !escalation;

  const submit = async () => {
    if (inFlightRef.current || !coordinationApi) {
      return;
    }
    const trimmedTitle = title.trim();
    const trimmedDescription = description.trim();
    if (!trimmedTitle) {
      setError(ESCALATION_TITLE_REQUIRED);
      return;
    }
    if (trimmedTitle.length > MAX_TITLE_LENGTH) {
      setError(ESCALATION_TITLE_TOO_LONG);
      return;
    }
    if (trimmedDescription.length > MAX_DESCRIPTION_LENGTH) {
      setError(ESCALATION_DESCRIPTION_TOO_LONG);
      return;
    }
    inFlightRef.current = true;
    setBusy(true);
    setError(null);
    const body: EscalationRaiseRequest = {
      item_type: itemType,
      item_id: itemId,
      title: trimmedTitle,
      ...(trimmedDescription ? { description: trimmedDescription } : {}),
    };
    const signature = JSON.stringify(body);
    if (keyRef.current?.signature !== signature) {
      keyRef.current = { signature, key: newIdempotencyKey() };
    }
    try {
      const token = await getToken();
      if (!token) {
        throw new ApiError('unauthorized', 401, 'UNAUTHENTICATED');
      }
      await coordinationApi.raiseEscalation(
        token,
        body,
        keyRef.current.key,
      );
      keyRef.current = null;
      setOpen(false);
      setTitle('');
      setDescription('');
      await onChanged();
    } catch (cause) {
      if (
        isApiError(cause) &&
        cause.kind !== 'network' &&
        cause.kind !== 'timeout'
      ) {
        keyRef.current = null;
      }
      if (isApiError(cause) && cause.kind === 'conflict') {
        setError(ESCALATION_CONFLICT_MESSAGE);
        setOpen(false);
        await onChanged();
      } else {
        setError(messageForApiError(cause));
      }
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  };

  if (!escalation && !canRaise && error === null) {
    return null;
  }

  const trimmedTitle = title.trim();
  const trimmedDescription = description.trim();

  return (
    <View style={styles.container}>
      {escalation ? (
        <View style={styles.escalation}>
          <Text testID="escalation-title" style={styles.escalationTitle}>
            {escalation.title}
          </Text>
          {escalation.description ? (
            <Text testID="escalation-description" style={styles.meta}>
              {escalation.description}
            </Text>
          ) : null}
          <Text testID="escalation-status" style={styles.status}>
            Escalated to FCO: {escalation.status}
          </Text>
        </View>
      ) : null}

      {error ? (
        <Text testID="escalate-error" style={styles.error}>
          {error}
        </Text>
      ) : null}

      {canRaise && !open ? (
        <Button
          testID="escalate-open"
          label="Escalate to FCO"
          variant="secondary"
          disabled={busy}
          onPress={() => {
            setError(null);
            setOpen(true);
          }}
        />
      ) : null}

      {canRaise && open ? (
        <View style={styles.form}>
          <Text style={styles.label}>Title (required)</Text>
          <TextInput
            testID="escalate-title"
            accessibilityLabel="Escalation title"
            value={title}
            onChangeText={setTitle}
            maxLength={MAX_TITLE_LENGTH}
            style={styles.input}
          />
          <Text testID="escalate-title-counter" style={styles.counter}>
            {trimmedTitle.length}/{MAX_TITLE_LENGTH}
          </Text>
          <Text style={styles.label}>Description (optional)</Text>
          <TextInput
            testID="escalate-description"
            accessibilityLabel="Escalation description"
            value={description}
            onChangeText={setDescription}
            maxLength={MAX_DESCRIPTION_LENGTH}
            multiline
            style={[styles.input, styles.multilineInput]}
          />
          <Text testID="escalate-description-counter" style={styles.counter}>
            {trimmedDescription.length}/{MAX_DESCRIPTION_LENGTH}
          </Text>
          <Button
            testID="escalate-submit"
            label="Submit escalation"
            loading={busy}
            onPress={() => {
              submit().catch(() => undefined);
            }}
          />
          <Button
            testID="escalate-cancel"
            label="Cancel"
            variant="secondary"
            disabled={busy}
            onPress={() => {
              setOpen(false);
              setError(null);
            }}
          />
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.md,
    padding: spacing.xl,
    marginBottom: spacing['3xl'],
    gap: spacing.md,
  },
  escalation: {
    gap: spacing.xs,
  },
  escalationTitle: {
    color: colors.textPrimary,
    fontSize: fontSizes.lg,
    fontWeight: fontWeights.bold,
  },
  status: {
    color: colors.primary,
    fontSize: fontSizes.md,
    fontWeight: fontWeights.bold,
  },
  meta: {
    color: colors.textMuted,
    fontSize: fontSizes.sm,
  },
  label: {
    color: colors.textSecondary,
    fontSize: fontSizes.sm,
    fontWeight: fontWeights.semibold,
  },
  input: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.lg,
    backgroundColor: colors.surface,
    fontSize: fontSizes.base,
    color: colors.textPrimary,
  },
  multilineInput: {
    minHeight: 72,
  },
  counter: {
    color: colors.textSubtle,
    fontSize: fontSizes.xs,
    alignSelf: 'flex-end',
  },
  form: {
    gap: spacing.md,
  },
  error: {
    color: colors.destructive,
  },
});
