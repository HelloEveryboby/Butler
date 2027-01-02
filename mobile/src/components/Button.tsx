import type { ReactNode } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { colors, radius, space, touchTarget } from '../theme/tokens';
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

const palette: Record<Variant, { bg: string; fg: string }> = {
  primary: { bg: colors.accentFill, fg: '#ffffff' },
  secondary: { bg: colors.accentSoft, fg: colors.accentInk },
  ghost: { bg: 'transparent', fg: colors.accentInk },
  danger: { bg: colors.dangerSoft, fg: colors.danger },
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
      hitSlop={size === 'sm' ? 6 : 0}
      style={({ pressed }) => [
        styles.base,
        size === 'sm' && styles.sm,
        { backgroundColor: tint.bg, opacity: inactive ? 0.4 : pressed ? 0.78 : 1 },
        fullWidth && styles.full,
      ]}
    >
      {loading ? (
        <ActivityIndicator size="small" color={tint.fg} />
      ) : (
        <View style={styles.content}>
          {left}
          <Text variant={size === 'sm' ? 'small' : 'bodyStrong'} color={tint.fg} style={styles.label}>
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
    minHeight: touchTarget,
    paddingHorizontal: space.xl,
    borderRadius: radius.lg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sm: {
    minHeight: 34,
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
