import { useState, type ReactNode } from 'react';
import {
  Pressable,
  StyleSheet,
  TextInput,
  View,
  type TextInputProps,
} from 'react-native';
import { colors, fonts, radius, space } from '../theme/tokens';
import { Text } from './Text';

interface Props extends TextInputProps {
  label?: string;
  hint?: string;
  error?: string;
  mono?: boolean;
  right?: ReactNode;
}

export function TextField({ label, hint, error, mono, right, style, ...rest }: Props) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={styles.wrap}>
      {label ? (
        <Text variant="small" color={colors.inkSoft} style={styles.label}>
          {label}
        </Text>
      ) : null}
      <View
        style={[
          styles.field,
          focused && styles.focused,
          error ? styles.errored : null,
        ]}
      >
        <TextInput
          {...rest}
          placeholderTextColor={colors.faint}
          onFocus={(event) => {
            setFocused(true);
            rest.onFocus?.(event);
          }}
          onBlur={(event) => {
            setFocused(false);
            rest.onBlur?.(event);
          }}
          style={[styles.input, mono && styles.mono, style]}
        />
        {right ? <View style={styles.right}>{right}</View> : null}
      </View>
      {error ? (
        <Text variant="micro" color={colors.danger}>
          {error}
        </Text>
      ) : hint ? (
        <Text variant="micro" color={colors.muted}>
          {hint}
        </Text>
      ) : null}
    </View>
  );
}

export function InlineAction({
  label,
  onPress,
  disabled,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Pressable
      onPress={disabled ? undefined : onPress}
      accessibilityRole="button"
      style={({ pressed }) => [styles.inline, { opacity: disabled ? 0.4 : pressed ? 0.6 : 1 }]}
    >
      <Text variant="small" color={colors.accent} style={styles.inlineText}>
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  wrap: {
    gap: space.sm,
  },
  label: {
    fontWeight: '600',
  },
  field: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    borderColor: colors.lineStrong,
    borderRadius: radius.md,
    backgroundColor: colors.surface,
    paddingHorizontal: space.md,
  },
  focused: {
    borderColor: colors.accent,
  },
  errored: {
    borderColor: colors.danger,
  },
  input: {
    flex: 1,
    minHeight: 46,
    color: colors.ink,
    fontFamily: fonts.sans,
    fontSize: 15,
    paddingVertical: space.sm,
  },
  mono: {
    fontFamily: fonts.mono,
    fontSize: 13,
  },
  right: {
    paddingLeft: space.sm,
  },
  inline: {
    paddingHorizontal: space.sm,
    paddingVertical: 6,
  },
  inlineText: {
    fontWeight: '600',
  },
});
