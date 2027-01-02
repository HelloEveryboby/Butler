import { useCallback, useEffect, useState } from 'react';
import { Alert, Pressable, StyleSheet, View } from 'react-native';
import { Badge } from '../components/Badge';
import { Card } from '../components/Card';
import { Notice } from '../components/Notice';
import { SubPage } from '../components/SubPage';
import { Text } from '../components/Text';
import { TextField } from '../components/TextField';
import { deleteMemory, getMemory, type MemoryPayload } from '../services/coreClient';
import { useApp } from '../state/AppProvider';
import { colors, space } from '../theme/tokens';

export default function MemoryScreen() {
  const { service } = useApp();
  const [query, setQuery] = useState('');
  const [data, setData] = useState<MemoryPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (keyword = '') => {
      if (!service.running) return;
      try {
        setError(null);
        setData(await getMemory(keyword));
      } catch (err) {
        setError(err instanceof Error ? err.message : '读取记忆失败');
      }
    },
    [service.running],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const confirmDelete = (id: number, task?: string) => {
    Alert.alert('删掉这条记忆？', task ?? '删除后 Butler 不会再记起这件事。', [
      { text: '取消', style: 'cancel' },
      {
        text: '删除',
        style: 'destructive',
        onPress: async () => {
          try {
            await deleteMemory(id);
            await load(query);
          } catch (err) {
            setError(err instanceof Error ? err.message : '删除失败');
          }
        },
      },
    ]);
  };

  return (
    <SubPage title="记忆" subtitle="Butler 记住的任务经验，来自内核的 MEMORY。">
      {!service.running ? <Notice tone="warn">内核离线，记忆读不到。</Notice> : null}
      {error ? <Notice tone="danger">{error}</Notice> : null}

      <TextField
        placeholder="搜索任务或结论"
        value={query}
        onChangeText={setQuery}
        onSubmitEditing={() => void load(query)}
        returnKeyType="search"
        autoCapitalize="none"
      />

      {data?.empty ? (
        <Notice>还没有记住的事。完成一次任务后，Butler 会把经验写在这里。</Notice>
      ) : null}

      {data?.items.length ? (
        <Card style={styles.card}>
          {data.items.map((item, index) => (
            <View key={item.id} style={[styles.row, index > 0 && styles.divider]}>
              <View style={styles.rowHead}>
                <Text variant="subheading" style={styles.flex} numberOfLines={2}>
                  {item.task ?? `记忆 #${item.id}`}
                </Text>
                {item.status ? (
                  <Badge label={item.status} tone={item.status === 'done' ? 'success' : 'neutral'} />
                ) : null}
              </View>
              {item.summary ? (
                <Text variant="small" color={colors.inkSoft}>
                  {item.summary}
                </Text>
              ) : null}
              {item.tools?.length ? (
                <Text variant="micro" color={colors.muted} numberOfLines={1}>
                  用过：{item.tools.join(' · ')}
                </Text>
              ) : null}
              <Pressable
                accessibilityRole="button"
                hitSlop={8}
                onPress={() => confirmDelete(item.id, item.task)}
              >
                <Text variant="small" color={colors.danger}>
                  删除
                </Text>
              </Pressable>
            </View>
          ))}
        </Card>
      ) : null}

      {data?.markdown_excerpt ? (
        <>
          <Text variant="label" color={colors.muted} style={styles.section}>
            MEMORY.md 最近内容
          </Text>
          <Card style={styles.card}>
            <Text variant="monoSmall" color={colors.inkSoft} numberOfLines={20}>
              {data.markdown_excerpt}
            </Text>
          </Card>
        </>
      ) : null}
    </SubPage>
  );
}

const styles = StyleSheet.create({
  card: {
    marginTop: space.md,
  },
  row: {
    gap: space.xs,
    paddingVertical: space.md,
  },
  divider: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
  },
  rowHead: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.sm,
  },
  flex: {
    flex: 1,
  },
  section: {
    marginTop: space.xl,
  },
});
