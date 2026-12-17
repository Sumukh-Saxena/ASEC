import React from 'react';
import { StyleSheet, Text } from 'react-native';
import { StatusKind, statusTone } from '../theme/status';
import {
  fontSizes,
  fontWeights,
  radii,
  spacing,
} from '../theme/tokens';

export interface StatusChipProps {
  kind: StatusKind;
  testID?: string;
}

/** Small shared status chip using the token-based status palette. */
export function StatusChip({ kind, testID }: StatusChipProps) {
  const tone = statusTone(kind);
  return (
    <Text
      testID={testID}
      style={[
        styles.chip,
        { color: tone.color, backgroundColor: tone.backgroundColor },
      ]}
    >
      {tone.label}
    </Text>
  );
}

const styles = StyleSheet.create({
  chip: {
    alignSelf: 'flex-start',
    fontSize: fontSizes.xs,
    fontWeight: fontWeights.bold,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 2,
    overflow: 'hidden',
  },
});
