import type { ReactNode } from 'react';
import { ScrollView, StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Screen } from '../../components/Screen';
import { Text } from '../../components/Text';
import { colors, layout, space } from '../../theme/tokens';

interface Props {
  kicker: string;
  title: string;
  subtitle: string;
  children: ReactNode;
  badge?: string;
}

export function PageScaffold({ kicker, title, subtitle, children, badge = 'V2 待补' }: Props) {
  return (
    <Screen edges={['top']}>
      <ScrollView
        style={styles.scroll}
        contentContainerStyle={styles.content}
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.inner}>
          <View style={styles.header}>
            <View style={styles.headerTop}>
              <Text variant="label" color={colors.muted}>
                {kicker}
              </Text>
              <Badge label={badge} tone="neutral" />
            </View>
            <Text variant="title">{title}</Text>
            <Text variant="small" color={colors.muted}>
              {subtitle}
            </Text>
          </View>
          {children}
        </View>
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  scroll: {
    flex: 1,
  },
  content: {
    paddingHorizontal: layout.gutter,
    paddingBottom: space['4xl'],
  },
  inner: {
    width: '100%',
    maxWidth: layout.maxWidth,
    alignSelf: 'center',
    gap: space['2xl'],
  },
  header: {
    paddingTop: space.lg,
    gap: space.xs,
  },
  headerTop: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: space.sm,
  },
});
