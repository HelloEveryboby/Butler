import type { ReactNode } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { colors, radius, space } from '../theme/tokens';
import { Text } from './Text';

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger';
type Size = 'md' | 'sm';

interface Props {
  label: string;
  onPress?: () => void;
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  disabled?: boolean;
  fullWidth?: boolean;
  left?: ReactNode;
  right?: ReactNode;
  testID?: string;
}

const palette: Record<Variant, { bg: string; border: string; fg: string }> = {
  primary: { bg: colors.accent, border: colors.accent, fg: colors.paper },
  secondary: { bg: colors.surface, border: colors.lineStrong, fg: colors.ink },
  ghost: { bg: 'transparent', border: 'transparent', fg: colors.inkSoft },
  danger: { bg: colors.dangerSoft, border: colors.dangerSoft, fg: colors.danger },
};

export function Button({
  label,
  onPress,
  variant = 'primary',
  size = 'md',
  loading,
  disabled,
  fullWidth,
  left,
  right,
  testID,
}: Props) {
  const tint = palette[variant];
  const inactive = disabled || loading;
  return (
    <Pressable
      testID={testID}
      onPress={inactive ? undefined : onPress}
      accessibilityRole="button"
      accessibilityState={{ disabled: Boolean(inactive), busy: Boolean(loading) }}
      style={({ pressed }) => [
        styles.base,
        size === 'sm' && styles.sm,
        {
          backgroundColor: tint.bg,
          borderColor: tint.border,
          opacity: inactive ? 0.42 : pressed ? 0.82 : 1,
        },
        fullWidth && styles.full,
      ]}
    >
      {loading ? (
        <ActivityIndicator size="small" color={tint.fg} />
      ) : (
        <View style={styles.content}>
          {left}
          <Text
            variant={size === 'sm' ? 'small' : 'bodyStrong'}
            color={tint.fg}
            style={styles.label}
          >
            {label}
          </Text>
          {right}
        </View>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    minHeight: 50,
    paddingHorizontal: space.xl,
    borderRadius: radius.lg,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sm: {
    minHeight: 36,
    paddingHorizontal: space.md,
    borderRadius: radius.md,
  },
  full: {
    alignSelf: 'stretch',
  },
  content: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
  },
  label: {
    textAlign: 'center',
  },
});
