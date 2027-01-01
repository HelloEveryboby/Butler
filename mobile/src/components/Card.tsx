import type { ReactNode } from 'react';
import { StyleSheet, View, type ViewStyle } from 'react-native';
import { colors, radius, space } from '../theme/tokens';

interface Props {
  children: ReactNode;
  style?: ViewStyle;
  tone?: 'surface' | 'alt' | 'accent' | 'sunken';
  padded?: boolean;
}

const tones = {
  surface: colors.surface,
  alt: colors.surfaceAlt,
  accent: colors.accentSoft,
  sunken: colors.surfaceSunken,
};

/** 对应 HIG 的 inset grouped 单元格：白色块浮在分组底色上，不用描边分层 */
export function Card({ children, style, tone = 'surface', padded = true }: Props) {
  return (
    <View style={[styles.base, { backgroundColor: tones[tone] }, padded && styles.padded, style]}>
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  base: {
    borderRadius: radius.md,
    overflow: 'hidden',
  },
  padded: {
    padding: space.lg,
  },
});
