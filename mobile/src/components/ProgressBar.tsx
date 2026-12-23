import { StyleSheet, View } from 'react-native';
import { colors, radius } from '../theme/tokens';

interface Props {
  value: number;
  height?: number;
  tone?: 'accent' | 'success' | 'danger' | 'muted';
  trackColor?: string;
}

const tones = {
  accent: colors.accent,
  success: colors.success,
  danger: colors.danger,
  muted: colors.faint,
};

export function ProgressBar({ value, height = 8, tone = 'accent', trackColor }: Props) {
  const clamped = Math.max(0, Math.min(1, value));
  return (
    <View
      style={[
        styles.track,
        { height, borderRadius: height / 2, backgroundColor: trackColor ?? colors.surfaceSunken },
      ]}
    >
      <View
        style={{
          width: `${clamped * 100}%`,
          height,
          borderRadius: height / 2,
          backgroundColor: tones[tone],
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  track: {
    width: '100%',
    overflow: 'hidden',
  },
});
