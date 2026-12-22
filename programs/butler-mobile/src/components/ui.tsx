import type { PropsWithChildren, ReactNode } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  type TextInputProps,
  View,
} from 'react-native';

import { colors, radius, spacing } from '@/theme';

export function ScreenHeader({
  eyebrow,
  title,
  subtitle,
  action,
}: {
  eyebrow?: string;
  title: string;
  subtitle?: string;
  action?: ReactNode;
}) {
  return (
    <View style={styles.header}>
      <View style={styles.headerText}>
        {eyebrow ? <Text style={styles.eyebrow}>{eyebrow}</Text> : null}
        <Text style={styles.title}>{title}</Text>
        {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
      </View>
      {action}
    </View>
  );
}

export function Button({
  children,
  onPress,
  variant = 'secondary',
  disabled = false,
  loading = false,
  compact = false,
}: PropsWithChildren<{
  onPress: () => void;
  variant?: 'primary' | 'secondary' | 'danger' | 'ghost';
  disabled?: boolean;
  loading?: boolean;
  compact?: boolean;
}>) {
  const isDisabled = disabled || loading;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: isDisabled }}
      disabled={isDisabled}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        compact && styles.buttonCompact,
        styles[`button_${variant}`],
        pressed && !isDisabled && styles.pressed,
        isDisabled && styles.disabled,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={variant === 'primary' ? colors.white : colors.accent} size="small" />
      ) : (
        <Text style={[styles.buttonText, styles[`buttonText_${variant}`]]}>{children}</Text>
      )}
    </Pressable>
  );
}

export function Field({
  label,
  hint,
  ...inputProps
}: TextInputProps & { label: string; hint?: string }) {
  return (
    <View style={styles.field}>
      <Text style={styles.fieldLabel}>{label}</Text>
      <TextInput
        autoCapitalize="none"
        autoCorrect={false}
        placeholderTextColor={colors.textMuted}
        selectionColor={colors.accent}
        {...inputProps}
        style={[styles.input, inputProps.multiline && styles.inputMultiline, inputProps.style]}
      />
      {hint ? <Text style={styles.fieldHint}>{hint}</Text> : null}
    </View>
  );
}

export function Notice({
  children,
  tone = 'info',
}: PropsWithChildren<{ tone?: 'info' | 'warning' | 'danger' | 'success' }>) {
  return (
    <View style={[styles.notice, styles[`notice_${tone}`]]}>
      <Text style={[styles.noticeText, tone === 'danger' && styles.dangerText]}>{children}</Text>
    </View>
  );
}

export function StatusPill({ status }: { status: string }) {
  const labels: Record<string, string> = {
    running: '执行中',
    waiting_confirm: '待确认',
    done: '已完成',
    failed: '失败',
    stopped: '已停止',
    sending: '等待响应',
  };
  return (
    <View
      style={[
        styles.statusPill,
        status === 'failed'
          ? styles.statusDanger
          : status === 'waiting_confirm'
            ? styles.statusWarning
            : styles.statusDefault,
      ]}
    >
      <Text
        style={[
          styles.statusText,
          status === 'failed'
            ? styles.dangerText
            : status === 'waiting_confirm'
              ? styles.warningText
              : null,
        ]}
      >
        {labels[status] ?? status}
      </Text>
    </View>
  );
}

export function ModeSwitch({
  mode,
  disabled,
  onChange,
}: {
  mode: 'remote' | 'standalone';
  disabled?: boolean;
  onChange: (mode: 'remote' | 'standalone') => void;
}) {
  return (
    <View style={styles.modeSwitch}>
      {(
        [
          ['remote', '远程 Butler'],
          ['standalone', '手机独立'],
        ] as const
      ).map(([value, label]) => (
        <Pressable
          key={value}
          accessibilityRole="button"
          accessibilityState={{ selected: mode === value, disabled }}
          disabled={disabled}
          onPress={() => onChange(value)}
          style={({ pressed }) => [
            styles.modeOption,
            mode === value && styles.modeOptionActive,
            pressed && styles.pressed,
            disabled && styles.disabled,
          ]}
        >
          <Text style={[styles.modeText, mode === value && styles.modeTextActive]}>{label}</Text>
        </Pressable>
      ))}
    </View>
  );
}

export function Card({ children, style }: PropsWithChildren<{ style?: object }>) {
  return <View style={[styles.card, style]}>{children}</View>;
}

const styles = StyleSheet.create({
  header: {
    alignItems: 'flex-start',
    flexDirection: 'row',
    gap: spacing.md,
    justifyContent: 'space-between',
    paddingBottom: spacing.lg,
    paddingHorizontal: spacing.xl,
    paddingTop: spacing.md,
  },
  headerText: { flex: 1 },
  eyebrow: {
    color: colors.accent,
    fontSize: 11,
    fontWeight: '700',
    letterSpacing: 1.8,
    marginBottom: spacing.xs,
  },
  title: { color: colors.text, fontSize: 30, fontWeight: '700', letterSpacing: -0.8 },
  subtitle: { color: colors.textMuted, fontSize: 13, lineHeight: 20, marginTop: spacing.xs },
  button: {
    alignItems: 'center',
    borderColor: colors.borderStrong,
    borderRadius: radius.medium,
    borderWidth: 1,
    justifyContent: 'center',
    minHeight: 44,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
  },
  buttonCompact: { minHeight: 36, paddingHorizontal: spacing.md, paddingVertical: spacing.sm },
  button_primary: { backgroundColor: colors.accent, borderColor: colors.accent },
  button_secondary: { backgroundColor: colors.surface },
  button_danger: { backgroundColor: colors.dangerSoft, borderColor: colors.danger },
  button_ghost: { backgroundColor: 'transparent', borderColor: 'transparent' },
  buttonText: { fontSize: 14, fontWeight: '600' },
  buttonText_primary: { color: colors.white },
  buttonText_secondary: { color: colors.text },
  buttonText_danger: { color: colors.danger },
  buttonText_ghost: { color: colors.accent },
  pressed: { opacity: 0.68 },
  disabled: { opacity: 0.45 },
  field: { gap: spacing.sm },
  fieldLabel: { color: colors.text, fontSize: 13, fontWeight: '600' },
  fieldHint: { color: colors.textMuted, fontSize: 12, lineHeight: 18 },
  input: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radius.medium,
    borderWidth: 1,
    color: colors.text,
    fontSize: 15,
    minHeight: 46,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
  },
  inputMultiline: { minHeight: 100, textAlignVertical: 'top' },
  notice: {
    backgroundColor: colors.accentSoft,
    borderRadius: radius.small,
    padding: spacing.md,
  },
  notice_info: { backgroundColor: colors.accentSoft },
  notice_warning: { backgroundColor: colors.warningSoft },
  notice_danger: { backgroundColor: colors.dangerSoft },
  notice_success: { backgroundColor: colors.accentSoft },
  noticeText: { color: colors.textMuted, fontSize: 13, lineHeight: 20 },
  dangerText: { color: colors.danger },
  warningText: { color: colors.warning },
  statusPill: {
    alignSelf: 'flex-start',
    backgroundColor: colors.surfaceMuted,
    borderRadius: 999,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
  },
  statusDefault: { backgroundColor: colors.accentSoft },
  statusWarning: { backgroundColor: colors.warningSoft },
  statusDanger: { backgroundColor: colors.dangerSoft },
  statusText: { color: colors.textMuted, fontSize: 11, fontWeight: '600' },
  modeSwitch: {
    backgroundColor: colors.border,
    borderRadius: radius.medium,
    flexDirection: 'row',
    gap: 3,
    padding: 3,
  },
  modeOption: {
    alignItems: 'center',
    borderRadius: 8,
    flex: 1,
    minHeight: 36,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
  },
  modeOptionActive: { backgroundColor: colors.surface },
  modeText: { color: colors.textMuted, fontSize: 12, fontWeight: '600' },
  modeTextActive: { color: colors.accent },
  card: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radius.large,
    borderWidth: 1,
    padding: spacing.lg,
  },
});
