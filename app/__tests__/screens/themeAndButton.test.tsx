import React from 'react';
import { StyleSheet } from 'react-native';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { Button, resolveButtonStyle } from '../../src/components/Button';
import {
  colors,
  fontSizes,
  fontWeights,
  minTouchTarget,
  opacity,
  radii,
  spacing,
} from '../../src/theme/tokens';

function flattenedStyle(element: { props: { style?: unknown } }) {
  return StyleSheet.flatten(element.props.style as never) ?? {};
}

describe('Batch 1 design tokens', () => {
  it('captures the existing colour clusters without inventing new values', () => {
    expect(colors.surface).toBe('#ffffff');
    expect(colors.textPrimary).toBe('#111827');
    expect(colors.textSecondary).toBe('#374151');
    expect(colors.border).toBe('#d1d5db');
    expect(colors.primary).toBe('#1d4ed8');
    expect(colors.primaryLight).toBe('#eff6ff');
    expect(colors.success).toBe('#166534');
    expect(colors.destructive).toBe('#b91c1c');
    expect(colors.warning).toBe('#92400e');
    expect(colors.warningLight).toBe('#fef3c7');
  });

  it('exposes the existing radii, font sizes, weights and spacing steps', () => {
    expect(radii.md).toBe(8);
    expect(radii.lg).toBe(16);
    expect(Object.values(fontSizes).sort((a, b) => a - b)).toEqual(
      [12, 13, 14, 15, 16, 17, 18, 20, 22, 24, 26],
    );
    expect(Object.values(fontWeights).sort()).toEqual(['600', '700']);
    expect(Object.values(spacing).sort((a, b) => a - b)).toEqual(
      [4, 7, 8, 10, 12, 14, 16, 20, 24, 32, 40],
    );
    expect(opacity.disabled).toBeLessThan(1);
    expect(opacity.pressed).toBeLessThan(1);
    expect(minTouchTarget).toBe(44);
  });
});

describe('Batch 1 shared Button', () => {
  it.each([
    ['primary', colors.primary, colors.textInverse],
    ['secondary', colors.secondary, colors.textPrimary],
    ['destructive', colors.destructive, colors.textInverse],
  ] as const)(
    'renders the %s variant from tokens with a 44pt minimum target',
    async (variant, backgroundColor, textColor) => {
      const onPress = jest.fn();
      await render(
        <Button label={`Action ${variant}`} variant={variant} onPress={onPress} />,
      );

      const button = screen.getByRole('button', { name: `Action ${variant}` });
      const style = flattenedStyle(button);
      expect(style.backgroundColor).toBe(backgroundColor);
      expect(style.borderRadius).toBe(radii.md);
      expect(style.minHeight).toBeGreaterThanOrEqual(44);

      const label = screen.getByText(`Action ${variant}`);
      expect(flattenedStyle(label).color).toBe(textColor);

      await fireEvent.press(button);
      expect(onPress).toHaveBeenCalledTimes(1);
    },
  );

  it('uses a pressed style on the same colour', () => {
    const resting = resolveButtonStyle('primary');
    const pressed = resolveButtonStyle('primary', { pressed: true });
    expect(pressed.backgroundColor).toBe(resting.backgroundColor);
    expect(pressed.opacity).toBe(opacity.pressed);
  });

  it('uses one consistent reduced-opacity disabled style on the same colour', async () => {
    const onPress = jest.fn();
    await render(
      <Button
        label="Disabled action"
        variant="destructive"
        disabled
        onPress={onPress}
      />,
    );

    const button = screen.getByRole('button', { name: 'Disabled action' });
    expect(button).toBeDisabled();
    const style = flattenedStyle(button);
    expect(style.backgroundColor).toBe(colors.destructive);
    expect(style.opacity).toBe(opacity.disabled);

    await fireEvent.press(button);
    expect(onPress).not.toHaveBeenCalled();
  });

  it('shows a loading indicator, disables presses and keeps the accessible name', async () => {
    const onPress = jest.fn();
    await render(
      <Button testID="publish" label="Publish" loading onPress={onPress} />,
    );

    const button = screen.getByRole('button', { name: 'Publish' });
    expect(button).toBeDisabled();
    expect(button.props.accessibilityState.busy).toBe(true);
    expect(flattenedStyle(button).opacity).toBe(opacity.disabled);
    expect(screen.getByTestId('publish-loading')).toBeTruthy();
    expect(screen.queryByText('Publish')).toBeNull();

    await fireEvent.press(button);
    expect(onPress).not.toHaveBeenCalled();
  });

  it('keeps testID and custom layout style on the underlying pressable', async () => {
    await render(
      <Button
        testID="save-button"
        label="Save"
        variant="secondary"
        style={{ marginTop: spacing['5xl'] }}
        onPress={jest.fn()}
      />,
    );

    const button = screen.getByTestId('save-button');
    expect(button.props.accessibilityRole).toBe('button');
    expect(flattenedStyle(button).marginTop).toBe(spacing['5xl']);
  });
});
