import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';
import { colors, radius, space } from '../theme/tokens';
import { Text } from './Text';

type Tone = 'info' | 'warn' | 'danger' | 'success';

const tones: Record<Tone, { bg: string; border: string; fg: string }> = {
  info: { bg: colors.infoSoft, border: '#c9d8e1', fg: colors.info },
  warn: { bg: colors.warnSoft, border: '#e5d3ad', fg: colors.warn },
  danger: { bg: colors.dangerSoft, border: '#e5c3be', fg: colors.danger },
  success: { bg: colors.successSoft, border: '#c5dacd', fg: colors.success },
};

interface Props {
  children: ReactNode;
  tone?: Tone;
  action?: ReactNode;
}

export function Notice({ children, tone = 'info', action }: Props) {
  const palette = tones[tone];
  return (
    <View
      style={[styles.base, { backgroundColor: palette.bg, borderColor: palette.border }]}
      accessibilityRole="alert"
    >
      <Text variant="small" color={palette.fg} style={styles.text}>
        {children}
      </Text>
      {action ? <View style={styles.action}>{action}</View> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  base: {
    borderWidth: 1,
    borderRadius: radius.md,
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
    gap: space.sm,
  },
  text: {
    flexShrink: 1,
  },
  action: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
  },
});
