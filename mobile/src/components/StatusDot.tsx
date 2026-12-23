import { StyleSheet, View } from 'react-native';
import { colors } from '../theme/tokens';

type Tone = 'accent' | 'success' | 'warn' | 'danger' | 'muted';

const tones: Record<Tone, string> = {
  accent: colors.accent,
  success: colors.success,
  warn: colors.warn,
  danger: colors.danger,
  muted: colors.faint,
};

export function StatusDot({ tone = 'muted', size = 8 }: { tone?: Tone; size?: number }) {
  return (
    <View
      style={[
        styles.dot,
        { width: size, height: size, borderRadius: size / 2, backgroundColor: tones[tone] },
      ]}
    />
  );
}

const styles = StyleSheet.create({
  dot: {
    flexShrink: 0,
  },
});
