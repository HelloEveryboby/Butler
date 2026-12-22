import { router } from 'expo-router';
import { Alert, FlatList, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Button, Card, ScreenHeader } from '@/components/ui';
import { useButler } from '@/state/butler';
import { colors, spacing } from '@/theme';

function formatTime(timestamp: number): string {
  return new Date(timestamp).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export default function HistoryScreen() {
  const {
    conversations,
    currentConversation,
    busyConversationId,
    selectConversation,
    deleteConversation,
    clearHistory,
  } = useButler();
  const history = conversations.filter((conversation) => conversation.messages.length > 0);

  const remove = (id: string, title: string) => {
    Alert.alert('删除这段对话？', `“${title}”只会从这台手机删除，远程 Butler 的记录不受影响。`, [
      { text: '取消', style: 'cancel' },
      { text: '删除', style: 'destructive', onPress: () => deleteConversation(id) },
    ]);
  };

  return (
    <SafeAreaView edges={['top']} style={styles.safeArea}>
      <ScreenHeader
        eyebrow="LOCAL ARCHIVE"
        title="历史"
        subtitle="最近 30 段对话，只保存在这台手机"
        action={
          <Button
            compact
            variant="ghost"
            disabled={!history.length || Boolean(busyConversationId)}
            onPress={() =>
              Alert.alert('清空全部历史？', '此操作无法撤销，模型密钥和连接设置会保留。', [
                { text: '取消', style: 'cancel' },
                { text: '全部清空', style: 'destructive', onPress: clearHistory },
              ])
            }
          >
            清空
          </Button>
        }
      />
      <FlatList
        data={history}
        keyExtractor={(item) => item.id}
        contentContainerStyle={styles.list}
        ListEmptyComponent={
          <View style={styles.empty}>
            <Text style={styles.emptyMark}>B</Text>
            <Text style={styles.emptyTitle}>还没有对话记录</Text>
            <Text style={styles.emptyText}>发出第一条消息后，会自动在这里留下记录。</Text>
          </View>
        }
        renderItem={({ item }) => {
          const latest = item.messages[item.messages.length - 1];
          const preview = latest?.content || latest?.job?.result || latest?.error || '等待结果';
          const current = currentConversation?.id === item.id;
          const active = busyConversationId === item.id;
          return (
            <Card style={styles.card}>
              <Pressable
                accessibilityRole="button"
                onPress={() => {
                  selectConversation(item.id);
                  router.navigate('/');
                }}
                style={({ pressed }) => [pressed && styles.pressed]}
              >
                <View style={styles.meta}>
                  <Text style={[styles.mode, item.mode === 'standalone' && styles.standalone]}>
                    {item.mode === 'remote' ? '远程 Butler' : '手机独立'}
                  </Text>
                  {current ? <Text style={styles.current}>当前对话</Text> : null}
                  <Text style={styles.time}>{formatTime(item.updatedAt)}</Text>
                </View>
                <Text numberOfLines={2} style={styles.title}>
                  {item.title}
                </Text>
                <Text numberOfLines={2} style={styles.preview}>
                  {preview}
                </Text>
              </Pressable>
              <View style={styles.footer}>
                <Text style={styles.count}>{item.messages.length} 条消息</Text>
                <Button
                  compact
                  variant="ghost"
                  disabled={active}
                  onPress={() => remove(item.id, item.title)}
                >
                  删除
                </Button>
              </View>
            </Card>
          );
        }}
      />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { backgroundColor: colors.canvas, flex: 1 },
  list: { flexGrow: 1, gap: spacing.md, paddingHorizontal: spacing.xl, paddingBottom: spacing.xl },
  card: { paddingBottom: spacing.xs },
  meta: { alignItems: 'center', flexDirection: 'row', gap: spacing.sm },
  mode: { color: colors.accent, fontSize: 11, fontWeight: '700' },
  standalone: { color: colors.textMuted },
  current: {
    backgroundColor: colors.accentSoft,
    borderRadius: 4,
    color: colors.accent,
    fontSize: 10,
    overflow: 'hidden',
    paddingHorizontal: 5,
    paddingVertical: 2,
  },
  time: { color: colors.textMuted, flex: 1, fontSize: 11, textAlign: 'right' },
  title: { color: colors.text, fontSize: 17, fontWeight: '700', lineHeight: 24, marginTop: spacing.md },
  preview: { color: colors.textMuted, fontSize: 13, lineHeight: 20, marginTop: spacing.sm },
  footer: {
    alignItems: 'center',
    borderTopColor: colors.border,
    borderTopWidth: 1,
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginTop: spacing.md,
    paddingTop: spacing.xs,
  },
  count: { color: colors.textMuted, fontSize: 11 },
  pressed: { opacity: 0.65 },
  empty: { alignItems: 'center', flex: 1, justifyContent: 'center', padding: spacing.xxl },
  emptyMark: {
    color: colors.borderStrong,
    fontFamily: 'serif',
    fontSize: 64,
    fontWeight: '700',
    marginBottom: spacing.lg,
  },
  emptyTitle: { color: colors.text, fontSize: 18, fontWeight: '700' },
  emptyText: { color: colors.textMuted, fontSize: 13, lineHeight: 20, marginTop: spacing.sm, textAlign: 'center' },
});
