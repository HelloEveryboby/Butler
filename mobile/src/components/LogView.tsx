import { useEffect, useRef, type ComponentRef } from 'react';
import { ScrollView, StyleSheet, View } from 'react-native';
import { colors, fonts, radius, space } from '../theme/tokens';
import { formatClock } from '../lib/format';
import type { InstallLog } from '../types';
import { Text } from './Text';

const levelColor = {
  info: colors.muted,
  success: colors.success,
  warn: colors.warn,
  error: colors.danger,
};

export function LogView({ logs, height = 190 }: { logs: InstallLog[]; height?: number }) {
  const ref = useRef<ComponentRef<typeof ScrollView>>(null);
  useEffect(() => {
    ref.current?.scrollToEnd({ animated: false });
  }, [logs.length]);

  return (
    <View style={[styles.wrap, { height }]}>
      <ScrollView ref={ref} contentContainerStyle={styles.content}>
        {logs.length === 0 ? (
          <Text variant="monoSmall" color={colors.faint}>
            等待安装开始…
          </Text>
        ) : (
          logs.map((log, index) => (
            <View key={`${log.at}-${index}`} style={styles.line}>
              <Text variant="monoSmall" color={colors.faint}>
                {formatClock(log.at)}
              </Text>
              <Text variant="monoSmall" color={levelColor[log.level]} style={styles.message}>
                {log.text}
              </Text>
            </View>
          ))
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    backgroundColor: colors.surfaceSunken,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.line,
  },
  content: {
    padding: space.md,
    gap: 3,
  },
  line: {
    flexDirection: 'row',
    gap: space.sm,
  },
  message: {
    flex: 1,
    fontFamily: fonts.mono,
  },
});
