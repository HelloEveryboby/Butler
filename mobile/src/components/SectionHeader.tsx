import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';
import { colors, space } from '../theme/tokens';
import { Text } from './Text';

interface Props {
  title: string;
  hint?: string;
  right?: ReactNode;
  eyebrow?: string;
}

export function SectionHeader({ title, hint, right, eyebrow }: Props) {
  return (
    <View style={styles.row}>
      <View style={styles.left}>
        {eyebrow ? (
          <Text variant="label" color={colors.muted} style={styles.eyebrow}>
            {eyebrow}
          </Text>
        ) : null}
        <Text variant="heading">{title}</Text>
        {hint ? (
          <Text variant="small" color={colors.muted} style={styles.hint}>
            {hint}
          </Text>
        ) : null}
      </View>
      {right}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
    gap: space.md,
  },
  left: {
    flex: 1,
    gap: space.xs,
  },
  eyebrow: {
    marginBottom: 2,
  },
  hint: {
    marginTop: 2,
  },
});
