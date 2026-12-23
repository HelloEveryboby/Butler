import { StyleSheet, View } from 'react-native';
import { colors, radius, space } from '../theme/tokens';
import { Text } from './Text';

type Tone = 'neutral' | 'accent' | 'success' | 'warn' | 'danger' | 'info';

const tones: Record<Tone, { bg: string; fg: string; border: string }> = {
  neutral: { bg: colors.surfaceAlt, fg: colors.inkSoft, border: colors.line },
  accent: { bg: colors.accentSoft, fg: colors.accentInk, border: colors.accentLine },
  success: { bg: colors.successSoft, fg: colors.success, border: '#c5dacd' },
  warn: { bg: colors.warnSoft, fg: colors.warn, border: '#e5d3ad' },
  danger: { bg: colors.dangerSoft, fg: colors.danger, border: '#e5c3be' },
  info: { bg: colors.infoSoft, fg: colors.info, border: '#c9d8e1' },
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
    paddingVertical: 3,
    borderRadius: radius.pill,
    borderWidth: 1,
  },
  text: {
    fontWeight: '600',
  },
});
