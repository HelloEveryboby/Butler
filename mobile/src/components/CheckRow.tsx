import { Ionicons } from '@expo/vector-icons';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { colors, radius, space } from '../theme/tokens';
import type { CheckStatus } from '../types';
import { Text } from './Text';

interface Props {
  title: string;
  detail: string;
  measured?: string;
  status: CheckStatus;
  fixLabel?: string;
  onFix?: () => void;
  fixing?: boolean;
}

const statusMeta: Record<
  CheckStatus,
  { icon: keyof typeof Ionicons.glyphMap; color: string; label: string; bg: string }
> = {
  idle: { icon: 'ellipse-outline', color: colors.faint, label: '待检测', bg: colors.surfaceAlt },
  running: { icon: 'sync-outline', color: colors.info, label: '检测中', bg: colors.infoSoft },
  pass: { icon: 'checkmark', color: colors.success, label: '通过', bg: colors.successSoft },
  warn: { icon: 'alert', color: colors.warn, label: '建议', bg: colors.warnSoft },
  fail: { icon: 'close', color: colors.danger, label: '需处理', bg: colors.dangerSoft },
};

export function CheckRow({
  title,
  detail,
  measured,
  status,
  fixLabel,
  onFix,
  fixing,
}: Props) {
  const meta = statusMeta[status];
  return (
    <View style={styles.row}>
      <View style={[styles.iconWrap, { backgroundColor: meta.bg }]}>
        {status === 'running' ? (
          <ActivityIndicator size="small" color={meta.color} />
        ) : (
          <Ionicons name={meta.icon} size={15} color={meta.color} />
        )}
      </View>
      <View style={styles.body}>
        <View style={styles.titleRow}>
          <Text variant="bodyStrong" style={styles.title}>
            {title}
          </Text>
          {measured ? (
            <Text variant="monoSmall" color={colors.muted}>
              {measured}
            </Text>
          ) : null}
        </View>
        <Text variant="micro" color={colors.muted} style={styles.detail}>
          {detail}
        </Text>
        {(status === 'fail' || status === 'warn') && fixLabel && onFix ? (
          <Pressable
            onPress={fixing ? undefined : onFix}
            accessibilityRole="button"
            style={({ pressed }) => [styles.fix, { opacity: pressed ? 0.65 : 1 }]}
          >
            <Text variant="micro" color={colors.accent} style={styles.fixText}>
              {fixing ? '处理中…' : fixLabel}
            </Text>
            <Ionicons name="arrow-forward" size={11} color={colors.accent} />
          </Pressable>
        ) : null}
      </View>
      <View style={[styles.badge, { backgroundColor: meta.bg }]}>
        <Text variant="micro" color={meta.color} style={styles.badgeText}>
          {meta.label}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.md,
    paddingVertical: space.md,
  },
  iconWrap: {
    width: 28,
    height: 28,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 1,
  },
  body: {
    flex: 1,
    gap: 2,
  },
  titleRow: {
    flexDirection: 'row',
    alignItems: 'baseline',
    justifyContent: 'space-between',
    gap: space.sm,
  },
  title: {
    flexShrink: 1,
  },
  detail: {
    lineHeight: 17,
  },
  fix: {
    marginTop: space.xs,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    alignSelf: 'flex-start',
  },
  fixText: {
    fontWeight: '600',
  },
  badge: {
    paddingHorizontal: space.sm,
    paddingVertical: 2,
    borderRadius: radius.pill,
    marginTop: 3,
  },
  badgeText: {
    fontWeight: '600',
  },
});
