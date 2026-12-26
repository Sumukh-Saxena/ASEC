import React, { useState } from 'react';
import { Linking, StyleSheet, Text, View } from 'react-native';
import { Button } from './Button';
import { colors, minTouchTarget, spacing } from '../theme/tokens';

export function PersonCall({ name, phone, testID }: {
  name: string;
  phone?: string | null;
  testID?: string;
}) {
  const [failed, setFailed] = useState(false);
  if (!phone || !/^\+[1-9][0-9]{1,14}$/.test(phone)) {
    return <Text style={styles.note}>No number yet</Text>;
  }
  return (
    <View>
      <Button
        label="☎"
        accessibilityLabel={`Call ${name}`}
        testID={testID}
        variant="secondary"
        style={styles.circle}
        onPress={async () => {
          setFailed(false);
          try {
            await Linking.openURL(`tel:${phone}`);
          } catch {
            setFailed(true);
          }
        }}
      />
      <Text style={styles.note}>{phone}</Text>
      {failed ? <Text accessibilityRole="alert" style={styles.note}>Could not open the dialer.</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  circle: {
    width: minTouchTarget,
    height: minTouchTarget,
    borderRadius: minTouchTarget / 2,
    paddingHorizontal: 0,
    paddingVertical: 0,
  },
  note: { color: colors.textPrimary, marginVertical: spacing.sm },
});
