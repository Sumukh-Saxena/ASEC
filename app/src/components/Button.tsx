import React from 'react';
import {
  ActivityIndicator,
  Pressable,
  PressableProps,
  StyleProp,
  StyleSheet,
  Text,
  TextStyle,
  ViewStyle,
} from 'react-native';
import {
  colors,
  fontSizes,
  fontWeights,
  minTouchTarget,
  opacity,
  radii,
  spacing,
} from '../theme/tokens';

export type ButtonVariant = 'primary' | 'secondary' | 'destructive';

export interface ButtonProps
  extends Omit<PressableProps, 'children' | 'style' | 'disabled'> {
  label: string;
  variant?: ButtonVariant;
  loading?: boolean;
  disabled?: boolean;
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
}

const VARIANT_PALETTE: Record<
  ButtonVariant,
  { backgroundColor: string; color: string; indicator: string }
> = {
  primary: {
    backgroundColor: colors.primary,
    color: colors.textInverse,
    indicator: colors.textInverse,
  },
  secondary: {
    backgroundColor: colors.secondary,
    color: colors.textPrimary,
    indicator: colors.textPrimary,
  },
  destructive: {
    backgroundColor: colors.destructive,
    color: colors.textInverse,
    indicator: colors.textInverse,
  },
};

export function resolveButtonStyle(
  variant: ButtonVariant,
  state: { pressed?: boolean; disabled?: boolean } = {},
): ViewStyle {
  const palette = VARIANT_PALETTE[variant];
  if (state.disabled) {
    return {
      backgroundColor: palette.backgroundColor,
      opacity: opacity.disabled,
    };
  }
  return {
    backgroundColor: palette.backgroundColor,
    ...(state.pressed ? { opacity: opacity.pressed } : {}),
  };
}

/**
 * Shared action button. Every variant keeps its own background colour when
 * disabled and only reduces opacity, so disabled state is consistent across
 * the app.
 */
export function Button({
  label,
  variant = 'primary',
  loading = false,
  disabled = false,
  style,
  textStyle,
  accessibilityLabel,
  accessibilityState,
  ...rest
}: ButtonProps) {
  const isDisabled = disabled || loading;
  const palette = VARIANT_PALETTE[variant];

  return (
    <Pressable
      {...rest}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{
        ...accessibilityState,
        disabled: isDisabled,
        busy: loading,
      }}
      disabled={isDisabled}
      style={({ pressed }) => [
        styles.base,
        resolveButtonStyle(variant, { pressed, disabled: isDisabled }),
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator
          testID={rest.testID ? `${rest.testID}-loading` : undefined}
          color={palette.indicator}
        />
      ) : (
        <Text style={[styles.label, { color: palette.color }, textStyle]}>
          {label}
        </Text>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    minHeight: minTouchTarget,
    borderRadius: radii.md,
    paddingVertical: spacing.xl,
    paddingHorizontal: spacing['3xl'],
    alignItems: 'center',
    justifyContent: 'center',
  },
  label: {
    fontSize: fontSizes.lg,
    fontWeight: fontWeights.semibold,
    textAlign: 'center',
  },
});
