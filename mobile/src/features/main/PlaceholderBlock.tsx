import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Card } from '../../components/Card';
import { SkeletonLines } from '../../components/Skeleton';
import { Text } from '../../components/Text';
import { colors, space } from '../../theme/tokens';

interface Props {
  title: string;
  hint: string;
  endpoints: string[];
  lines?: number;
  children?: ReactNode;
}

export function PlaceholderBlock({ title, hint, endpoints, lines = 2, children }: Props) {
  return (
    <View style={styles.wrap}>
      <View style={styles.head}>
        <Text variant="subheading">{title}</Text>
        <Badge label="空" tone="neutral" />
      </View>
      <Text variant="micro" color={colors.muted}>
        {hint}
      </Text>
      <Card style={styles.card}>
        {children ?? <SkeletonLines count={lines} />}
      </Card>
      <View style={styles.endpoints}>
        {endpoints.map((endpoint) => (
          <Badge key={endpoint} label={endpoint} tone="neutral" mono />
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    gap: space.sm,
  },
  head: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: space.md,
  },
  card: {
    borderStyle: 'dashed',
    marginTop: space.xs,
  },
  endpoints: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
    marginTop: 2,
  },
});
