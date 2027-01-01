import { StyleSheet, View } from 'react-native';
import { colors, radius, space } from '../theme/tokens';
import { Text } from './Text';

type Tone = 'neutral' | 'accent' | 'success' | 'warn' | 'danger' | 'info';

const tones: Record<Tone, { bg: string; fg: string; border: string }> = {
  neutral: { bg: colors.surfaceSunken, fg: colors.inkSoft, border: 'transparent' },
  accent: { bg: colors.accentSoft, fg: colors.accentInk, border: 'transparent' },
  success: { bg: colors.successSoft, fg: colors.success, border: 'transparent' },
  warn: { bg: colors.warnSoft, fg: colors.warn, border: 'transparent' },
  danger: { bg: colors.dangerSoft, fg: colors.danger, border: 'transparent' },
  info: { bg: colors.infoSoft, fg: colors.info, border: 'transparent' },
};

interface Props {
  label: string;
  tone?: Tone;
  mono?: boolean;
}

export function Badge({ label, tone = 'neutral', mono }: Props) {
  const palette = tones[tone];
  return (
    <View
      style={[
        styles.base,
        { backgroundColor: palette.bg, borderColor: palette.border },
      ]}
    >
      <Text variant={mono ? 'monoSmall' : 'micro'} color={palette.fg} style={styles.text}>
        {label}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  base: {
    alignSelf: 'flex-start',
    paddingHorizontal: space.sm,
    paddingVertical: 2,
    borderRadius: radius.pill,
    borderWidth: 1,
  },
  text: {
    fontWeight: '600',
  },
});
