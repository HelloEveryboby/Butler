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

export function Card({ children, style, tone = 'surface', padded = true }: Props) {
  return (
    <View
      style={[
        styles.base,
        { backgroundColor: tones[tone] },
        padded && styles.padded,
        tone === 'accent' && styles.accentBorder,
        style,
      ]}
    >
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  base: {
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.line,
  },
  padded: {
    padding: space.lg,
  },
  accentBorder: {
    borderColor: colors.accentLine,
  },
});
