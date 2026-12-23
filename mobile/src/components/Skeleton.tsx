import { StyleSheet, View, type StyleProp, type ViewStyle } from 'react-native';
import { colors, radius } from '../theme/tokens';

export function Skeleton({ style }: { style?: StyleProp<ViewStyle> }) {
  return <View style={[styles.base, style]} />;
}

export function SkeletonLines({ count = 3 }: { count?: number }) {
  return (
    <View style={styles.lines}>
      {Array.from({ length: count }).map((_, index) => (
        <Skeleton
          key={index}
          style={[styles.line, { width: index === count - 1 ? '62%' : '100%' }]}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  base: {
    backgroundColor: colors.lineStrong,
    borderRadius: radius.sm,
    height: 12,
  },
  lines: {
    gap: 8,
  },
  line: {
    height: 10,
  },
});
