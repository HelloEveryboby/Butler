import { Ionicons } from '@expo/vector-icons';
import type { ReactNode } from 'react';
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Text } from '../../components/Text';
import { colors, layout, radius, space } from '../../theme/tokens';

interface Props {
  step: number;
  total?: number;
  onBack?: () => void;
  children: ReactNode;
  footer?: ReactNode;
  scroll?: boolean;
}

const STEP_NAMES = ['欢迎', '环境检测', '资源包', '安装', '必要配置', '完成'];

export function OnboardingShell({
  step,
  total = 6,
  onBack,
  children,
  footer,
  scroll = true,
}: Props) {
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <View style={styles.topBar}>
          <View style={styles.topLeft}>
            {onBack ? (
              <Pressable
                onPress={onBack}
                accessibilityRole="button"
                accessibilityLabel="返回上一步"
                hitSlop={10}
                style={styles.back}
              >
                <Ionicons name="arrow-back" size={18} color={colors.inkSoft} />
              </Pressable>
            ) : (
              <View style={styles.backPlaceholder} />
            )}
            <Text variant="label" color={colors.muted}>
              Butler 安装
            </Text>
          </View>
          <Text variant="monoSmall" color={colors.muted}>
            {String(step + 1).padStart(2, '0')} / {String(total).padStart(2, '0')} ·{' '}
            {STEP_NAMES[step] ?? ''}
          </Text>
        </View>

        <View style={styles.segments}>
          {Array.from({ length: total }).map((_, index) => (
            <View
              key={index}
              style={[
                styles.segment,
                index < step && styles.segmentDone,
                index === step && styles.segmentCurrent,
              ]}
            />
          ))}
        </View>

        {scroll ? (
          <ScrollView
            style={styles.flex}
            contentContainerStyle={styles.content}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
          >
            {children}
          </ScrollView>
        ) : (
          <View style={[styles.flex, styles.content]}>{children}</View>
        )}

        {footer ? <View style={styles.footer}>{footer}</View> : null}
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.paper,
  },
  flex: {
    flex: 1,
  },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: layout.gutter,
    paddingTop: space.sm,
    paddingBottom: space.md,
  },
  topLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
  },
  back: {
    width: 28,
    height: 28,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.surfaceAlt,
  },
  backPlaceholder: {
    width: 28,
    height: 28,
  },
  segments: {
    flexDirection: 'row',
    gap: 4,
    paddingHorizontal: layout.gutter,
    paddingBottom: space.lg,
  },
  segment: {
    flex: 1,
    height: 3,
    borderRadius: 2,
    backgroundColor: colors.surfaceSunken,
  },
  segmentDone: {
    backgroundColor: colors.accentLine,
  },
  segmentCurrent: {
    backgroundColor: colors.accent,
  },
  content: {
    paddingHorizontal: layout.gutter,
    paddingBottom: space['3xl'],
    gap: space['2xl'],
  },
  footer: {
    paddingHorizontal: layout.gutter,
    paddingTop: space.md,
    paddingBottom: space.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
    backgroundColor: colors.paper,
    gap: space.sm,
  },
});
