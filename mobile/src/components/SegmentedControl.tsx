import { Pressable, StyleSheet, View } from 'react-native';
import { colors, radius, space } from '../theme/tokens';
import { Text } from './Text';

interface Option<T extends string> {
  value: T;
  label: string;
  hint?: string;
}

interface Props<T extends string> {
  options: Option<T>[];
  value: T;
  onChange: (value: T) => void;
}

export function SegmentedControl<T extends string>({ options, value, onChange }: Props<T>) {
  return (
    <View style={styles.wrap}>
      {options.map((option) => {
        const active = option.value === value;
        return (
          <Pressable
            key={option.value}
            onPress={() => onChange(option.value)}
            accessibilityRole="radio"
            accessibilityState={{ selected: active }}
            style={({ pressed }) => [
              styles.item,
              active && styles.active,
              { opacity: pressed ? 0.75 : 1 },
            ]}
          >
            <Text
              variant="small"
              color={active ? colors.accentInk : colors.inkSoft}
              style={active ? styles.activeText : undefined}
            >
              {option.label}
            </Text>
            {option.hint ? (
              <Text variant="micro" color={active ? colors.accent : colors.muted}>
                {option.hint}
              </Text>
            ) : null}
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flexDirection: 'row',
    backgroundColor: colors.surfaceAlt,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.line,
    padding: 3,
    gap: 3,
  },
  item: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: space.sm,
    borderRadius: radius.sm,
    gap: 1,
  },
  active: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.accentLine,
  },
  activeText: {
    fontWeight: '600',
  },
});
