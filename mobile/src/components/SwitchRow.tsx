import { StyleSheet, Switch, View } from 'react-native';
import { colors, space } from '../theme/tokens';
import { Text } from './Text';

interface Props {
  title: string;
  detail?: string;
  value: boolean;
  onChange: (value: boolean) => void;
  disabled?: boolean;
}

export function SwitchRow({ title, detail, value, onChange, disabled }: Props) {
  return (
    <View style={styles.row}>
      <View style={styles.texts}>
        <Text variant="body">{title}</Text>
        {detail ? (
          <Text variant="micro" color={colors.muted} style={styles.detail}>
            {detail}
          </Text>
        ) : null}
      </View>
      <Switch
        value={value}
        onValueChange={onChange}
        disabled={disabled}
        trackColor={{ false: colors.surfaceSunken, true: colors.accentLine }}
        thumbColor={value ? colors.accent : colors.surface}
        ios_backgroundColor={colors.surfaceSunken}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.lg,
  },
  texts: {
    flex: 1,
    gap: 2,
  },
  detail: {
    marginTop: 1,
  },
});
