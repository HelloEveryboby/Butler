import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import type { ReactNode } from 'react';
import { Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { Screen } from './Screen';
import { Text } from './Text';
import { colors, layout, space, touchTarget } from '../theme/tokens';

interface Props {
  title: string;
  subtitle?: string;
  children: ReactNode;
  right?: ReactNode;
}

/** 二级页面外壳：返回键 + 大标题 + 可滚动内容 */
export function SubPage({ title, subtitle, children, right }: Props) {
  const router = useRouter();
  return (
    <Screen edges={['top']}>
      <View style={styles.bar}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="返回"
          hitSlop={8}
          onPress={() => (router.canGoBack() ? router.back() : router.replace('/'))}
          style={styles.back}
        >
          <Ionicons name="chevron-back" size={20} color={colors.accent} />
          <Text variant="body" color={colors.accent}>
            返回
          </Text>
        </Pressable>
        {right}
      </View>
      <ScrollView contentContainerStyle={styles.content} showsVerticalScrollIndicator={false}>
        <View style={styles.inner}>
          <Text variant="title">{title}</Text>
          {subtitle ? (
            <Text variant="small" color={colors.muted} style={styles.subtitle}>
              {subtitle}
            </Text>
          ) : null}
          {children}
        </View>
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  bar: {
    minHeight: touchTarget,
    paddingHorizontal: layout.gutter,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  back: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 2,
    minHeight: touchTarget,
  },
  content: {
    paddingBottom: space['4xl'],
  },
  inner: {
    width: '100%',
    maxWidth: layout.maxWidth,
    alignSelf: 'center',
    paddingHorizontal: layout.gutter,
  },
  subtitle: {
    marginTop: space.xs,
    marginBottom: space.xl,
  },
});
