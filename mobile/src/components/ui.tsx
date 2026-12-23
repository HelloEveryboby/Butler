import React from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  View,
  type StyleProp,
  type ViewStyle,
} from 'react-native';

import { colors, font, fontSize, radius, shadow, space } from '../theme/tokens';
import { Icon, type IconName } from './Icon';

type Tone = 'ok' | 'warn' | 'bad' | 'live' | 'idle' | 'line';

const TONE_STYLE: Record<Tone, { bg: string; fg: string }> = {
  ok: { bg: colors.okSoft, fg: colors.ok },
  warn: { bg: colors.warnSoft, fg: colors.warn },
  bad: { bg: colors.badSoft, fg: colors.bad },
  live: { bg: colors.accentSoft, fg: colors.accent },
  idle: { bg: colors.paper3, fg: colors.muted },
  line: { bg: 'transparent', fg: colors.inkSoft },
};

export function Badge({ label, tone = 'line' }: { label: string; tone?: Tone }): React.JSX.Element {
  const palette = TONE_STYLE[tone];
  return (
    <View
      style={[
        styles.badge,
        { backgroundColor: palette.bg },
        tone === 'line' ? styles.badgeLine : null,
      ]}
    >
      <Text style={[styles.badgeText, { color: palette.fg }]}>{label}</Text>
    </View>
  );
}

export function SectionTitle({
  title,
  meta,
  right,
}: {
  title: string;
  meta?: string;
  right?: React.ReactNode;
}): React.JSX.Element {
  return (
    <View style={styles.sectionTitle}>
      <View style={styles.sectionTitleLeft}>
        <Text style={styles.sectionTitleText}>{title}</Text>
        {meta ? <Text style={styles.sectionTitleMeta}>{meta}</Text> : null}
      </View>
      {right}
    </View>
  );
}

export function Card({
  children,
  style,
}: {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
}): React.JSX.Element {
  return <View style={[styles.card, style]}>{children}</View>;
}

export function Button({
  label,
  onPress,
  variant = 'primary',
  disabled = false,
  icon,
  loading = false,
}: {
  label: string;
  onPress: () => void;
  variant?: 'primary' | 'secondary';
  disabled?: boolean;
  icon?: IconName;
  loading?: boolean;
}): React.JSX.Element {
  const isPrimary = variant === 'primary';
  const fg = isPrimary ? '#f6fbf8' : colors.ink;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      disabled={disabled || loading}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        isPrimary ? styles.buttonPrimary : styles.buttonSecondary,
        pressed && !disabled ? styles.buttonPressed : null,
        disabled ? styles.buttonDisabled : null,
      ]}
    >
      {loading ? (
        <ActivityIndicator size="small" color={fg} />
      ) : (
        <>
          {icon ? <Icon name={icon} size={16} color={fg} /> : null}
          <Text style={[styles.buttonText, { color: fg }]}>{label}</Text>
        </>
      )}
    </Pressable>
  );
}

export function Row({
  icon,
  iconTone = 'plain',
  title,
  sub,
  right,
  onPress,
  last = false,
}: {
  icon?: IconName;
  iconTone?: 'plain' | 'accent';
  title: string;
  sub?: string;
  right?: React.ReactNode;
  onPress?: () => void;
  last?: boolean;
}): React.JSX.Element {
  const content = (
    <View style={[styles.row, last ? styles.rowLast : null]}>
      {icon ? (
        <View style={[styles.rowIcon, iconTone === 'accent' ? styles.rowIconAccent : null]}>
          <Icon name={icon} size={17} color={iconTone === 'accent' ? colors.accent : colors.inkSoft} />
        </View>
      ) : null}
      <View style={styles.rowMain}>
        <Text style={styles.rowTitle}>{title}</Text>
        {sub ? <Text style={styles.rowSub}>{sub}</Text> : null}
      </View>
      {right ?? null}
    </View>
  );

  if (!onPress) return content;
  return (
    <Pressable onPress={onPress} style={({ pressed }) => (pressed ? styles.rowPressed : null)}>
      {content}
    </Pressable>
  );
}

export function Chip({
  label,
  active = false,
  onPress,
}: {
  label: string;
  active?: boolean;
  onPress: () => void;
}): React.JSX.Element {
  return (
    <Pressable
      onPress={onPress}
      style={[styles.chip, active ? styles.chipActive : null]}
      accessibilityRole="button"
      accessibilityState={{ selected: active }}
    >
      <Text style={[styles.chipText, active ? styles.chipTextActive : null]}>{label}</Text>
    </Pressable>
  );
}

export function ProgressBar({
  value,
  height = 6,
  tone = 'accent',
}: {
  value: number;
  height?: number;
  tone?: 'accent' | 'muted';
}): React.JSX.Element {
  const pct = Math.max(0, Math.min(1, value));
  return (
    <View style={[styles.progressTrack, { height, borderRadius: height }]}>
      <View
        style={{
          width: `${pct * 100}%`,
          height,
          borderRadius: height,
          backgroundColor: tone === 'accent' ? colors.accent : colors.lineStrong,
        }}
      />
    </View>
  );
}

/** 主界面的“下一版”占位块：虚线 + v2 标签 */
export function Placeholder({
  title,
  children,
}: {
  title: string;
  children: string;
}): React.JSX.Element {
  return (
    <View style={styles.placeholder}>
      <View style={styles.placeholderTag}>
        <Text style={styles.placeholderTagText}>V2</Text>
      </View>
      <View style={styles.placeholderMain}>
        <Text style={styles.placeholderTitle}>{title}</Text>
        <Text style={styles.placeholderText}>{children}</Text>
      </View>
    </View>
  );
}

export function StatTriple({
  items,
}: {
  items: { value: string; label: string }[];
}): React.JSX.Element {
  return (
    <View style={styles.stats}>
      {items.map((item, index) => (
        <View key={item.label} style={[styles.stat, index > 0 ? styles.statDivider : null]}>
          <Text style={styles.statValue}>{item.value}</Text>
          <Text style={styles.statLabel}>{item.label}</Text>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    height: 22,
    paddingHorizontal: 8,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgeLine: {
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.lineStrong,
  },
  badgeText: {
    fontSize: 11,
    fontFamily: font.body,
  },
  sectionTitle: {
    flexDirection: 'row',
    alignItems: 'baseline',
    justifyContent: 'space-between',
    marginTop: space(6),
    marginBottom: space(3),
  },
  sectionTitleLeft: { flexDirection: 'row', alignItems: 'baseline' },
  sectionTitleText: {
    fontFamily: font.serif,
    fontSize: 15.5,
    color: colors.ink,
    fontWeight: '600',
  },
  sectionTitleMeta: {
    marginLeft: 6,
    fontFamily: font.mono,
    fontSize: 10,
    color: colors.muted,
  },
  card: {
    backgroundColor: colors.paper2,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.line,
    borderRadius: radius.md,
    padding: space(4),
    ...shadow.card,
  },
  button: {
    height: 46,
    borderRadius: radius.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 7,
    paddingHorizontal: space(4),
  },
  buttonPrimary: { backgroundColor: colors.accent, borderWidth: 1, borderColor: colors.accent },
  buttonSecondary: { backgroundColor: colors.paper2, borderWidth: 1, borderColor: colors.lineStrong },
  buttonPressed: { opacity: 0.86, transform: [{ translateY: 1 }] },
  buttonDisabled: { opacity: 0.45 },
  buttonText: { fontFamily: font.body, fontSize: 14, fontWeight: '600' },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: space(3.5),
    paddingVertical: space(3),
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.line,
  },
  rowLast: { borderBottomWidth: 0 },
  rowPressed: { backgroundColor: colors.paper3 },
  rowIcon: {
    width: 34,
    height: 34,
    borderRadius: radius.sm,
    backgroundColor: colors.paper3,
    alignItems: 'center',
    justifyContent: 'center',
  },
  rowIconAccent: { backgroundColor: colors.accentSoft },
  rowMain: { flex: 1 },
  rowTitle: { fontFamily: font.body, fontSize: 13.5, color: colors.ink },
  rowSub: { fontFamily: font.body, fontSize: 11.5, color: colors.muted, marginTop: 2 },
  chip: {
    height: 31,
    paddingHorizontal: 13,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.paper2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  chipActive: { backgroundColor: colors.accent, borderColor: colors.accent },
  chipText: { fontSize: 12.5, fontFamily: font.body, color: colors.inkSoft },
  chipTextActive: { color: '#f5faf7' },
  progressTrack: { backgroundColor: colors.paper3, overflow: 'hidden', width: '100%' },
  placeholder: {
    flexDirection: 'row',
    gap: 10,
    padding: space(3),
    borderRadius: radius.md,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.lineStrong,
    backgroundColor: '#fbf9f4',
  },
  placeholderTag: {
    backgroundColor: colors.accentSoft,
    borderRadius: 4,
    paddingHorizontal: 5,
    paddingVertical: 3,
    height: 18,
    marginTop: 1,
  },
  placeholderTagText: {
    fontFamily: font.mono,
    fontSize: 9,
    color: colors.accent,
  },
  placeholderMain: { flex: 1 },
  placeholderTitle: {
    fontFamily: font.body,
    fontSize: 12.5,
    fontWeight: '600',
    color: colors.inkSoft,
    marginBottom: 2,
  },
  placeholderText: {
    fontFamily: font.body,
    fontSize: 11.5,
    lineHeight: 17,
    color: colors.muted,
  },
  stats: {
    flexDirection: 'row',
    backgroundColor: colors.paper2,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.line,
    borderRadius: radius.md,
    paddingVertical: space(3),
  },
  stat: { flex: 1, alignItems: 'center' },
  statDivider: { borderLeftWidth: StyleSheet.hairlineWidth, borderLeftColor: colors.line },
  statValue: {
    fontFamily: font.serif,
    fontSize: 18,
    fontWeight: '600',
    color: colors.ink,
  },
  statLabel: { fontFamily: font.body, fontSize: fontSize.micro, color: colors.muted, marginTop: 2 },
});
