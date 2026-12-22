import { router } from 'expo-router';
import { useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  FlatList,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { ChatMessageView } from '@/components/chat-message';
import { Button, ModeSwitch, Notice, ScreenHeader } from '@/components/ui';
import { useButler } from '@/state/butler';
import { colors, radius, spacing } from '@/theme';

const EXAMPLES = ['帮我安排今天最重要的三件事', '把这段文字整理成待办清单：', '帮我把一个目标拆成可执行的计划'];

export default function ChatScreen() {
  const {
    ready,
    settings,
    currentConversation,
    busyConversationId,
    storageError,
    sendMessage,
    stopCurrent,
    respondApproval,
    newConversation,
    changeMode,
  } = useButler();
  const [draft, setDraft] = useState('');
  const listRef = useRef<FlatList>(null);

  if (!ready) {
    return (
      <SafeAreaView style={styles.loading}>
        <ActivityIndicator color={colors.accent} size="large" />
        <Text style={styles.loadingText}>正在打开 Butler</Text>
      </SafeAreaView>
    );
  }

  const busy = Boolean(busyConversationId);
  const busyCurrent = busyConversationId === currentConversation.id;
  const missingRemote =
    currentConversation.mode === 'remote' && (!settings.remoteBaseUrl || !settings.remoteToken);
  const missingStandalone =
    currentConversation.mode === 'standalone' &&
    (!settings.standaloneBaseUrl || !settings.standaloneApiKey || !settings.standaloneModel);

  const submit = async () => {
    const text = draft.trim();
    if (!text || busy) return;
    setDraft('');
    await sendMessage(text);
  };

  return (
    <SafeAreaView edges={['top']} style={styles.safeArea}>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={styles.container}
      >
        <ScreenHeader
          eyebrow="BUTLER"
          title={currentConversation.messages.length ? currentConversation.title : '今天要处理什么？'}
          subtitle={
            currentConversation.mode === 'remote'
              ? '任务在你的 Butler 服务上执行'
              : '直接连接模型，对话保存在这台手机'
          }
          action={
            <Button
              compact
              disabled={busy}
              onPress={() => {
                setDraft('');
                newConversation();
              }}
            >
              新对话
            </Button>
          }
        />

        <View style={styles.modeWrap}>
          <ModeSwitch
            mode={currentConversation.mode}
            disabled={busy}
            onChange={(mode) => {
              if (mode !== currentConversation.mode) {
                setDraft('');
                void changeMode(mode).catch((error) =>
                  Alert.alert('切换失败', (error as Error).message),
                );
              }
            }}
          />
        </View>

        {storageError ? (
          <View style={styles.noticeWrap}>
            <Notice tone="danger">{storageError}</Notice>
          </View>
        ) : null}

        {missingRemote || missingStandalone ? (
          <View style={styles.noticeWrap}>
            <Notice tone="warning">
              {missingRemote
                ? '先填写 Butler 地址和访问令牌，再开始远程对话。'
                : '先填写模型 API 地址、Key 和模型名称，再开始独立对话。'}
            </Notice>
            <Button compact variant="ghost" onPress={() => router.navigate('/settings')}>
              去设置
            </Button>
          </View>
        ) : null}

        {busyConversationId && !busyCurrent ? (
          <View style={styles.noticeWrap}>
            <Notice>另一个对话仍在执行，完成后即可发送新任务。</Notice>
          </View>
        ) : null}

        <FlatList
          ref={listRef}
          data={currentConversation.messages}
          keyExtractor={(item) => item.id}
          renderItem={({ item }) => (
            <ChatMessageView message={item} onRespond={respondApproval} />
          )}
          contentContainerStyle={styles.thread}
          keyboardShouldPersistTaps="handled"
          onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
          ListEmptyComponent={
            <View style={styles.empty}>
              <Text style={styles.emptyTitle}>把要做的事说清楚</Text>
              <Text style={styles.emptyText}>
                {currentConversation.mode === 'remote'
                  ? 'Butler 会展示执行过程；涉及权限时会先等你确认。'
                  : '独立模式只进行模型对话，不会操作电脑文件或 Butler 工具。'}
              </Text>
              <View style={styles.examples}>
                {EXAMPLES.map((example) => (
                  <Pressable
                    key={example}
                    onPress={() => setDraft(example)}
                    style={({ pressed }) => [styles.example, pressed && styles.pressed]}
                  >
                    <Text style={styles.exampleText}>{example}</Text>
                    <Text style={styles.exampleArrow}>填入</Text>
                  </Pressable>
                ))}
              </View>
            </View>
          }
        />

        <View style={styles.composer}>
          <TextInput
            accessibilityLabel="对话内容"
            editable={!busy}
            maxLength={12000}
            multiline
            onChangeText={setDraft}
            placeholder={busy ? 'Butler 正在处理上一项任务' : '说一件要做的事…'}
            placeholderTextColor={colors.textMuted}
            selectionColor={colors.accent}
            style={styles.composerInput}
            value={draft}
          />
          <View style={styles.composerActions}>
            <Text style={styles.hint}>
              {busyCurrent
                ? currentConversation.mode === 'remote'
                  ? '执行中，可查看步骤或停止'
                  : '等待模型返回，可随时停止'
                : '内容按当前模式发送'}
            </Text>
            {busyCurrent ? (
              <Button compact variant="danger" onPress={() => void stopCurrent()}>
                停止
              </Button>
            ) : (
              <Button
                compact
                variant="primary"
                disabled={!draft.trim() || busy}
                loading={busyCurrent}
                onPress={() => void submit()}
              >
                发送
              </Button>
            )}
          </View>
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { backgroundColor: colors.canvas, flex: 1 },
  container: { flex: 1 },
  loading: {
    alignItems: 'center',
    backgroundColor: colors.canvas,
    flex: 1,
    gap: spacing.md,
    justifyContent: 'center',
  },
  loadingText: { color: colors.textMuted, fontSize: 13 },
  modeWrap: { paddingBottom: spacing.md, paddingHorizontal: spacing.xl },
  noticeWrap: { marginBottom: spacing.sm, paddingHorizontal: spacing.xl },
  thread: { flexGrow: 1, padding: spacing.xl, paddingTop: spacing.sm },
  empty: { flex: 1, justifyContent: 'center', paddingVertical: spacing.xxl },
  emptyTitle: { color: colors.text, fontSize: 21, fontWeight: '700', letterSpacing: -0.3 },
  emptyText: { color: colors.textMuted, fontSize: 14, lineHeight: 22, marginTop: spacing.sm },
  examples: { gap: spacing.sm, marginTop: spacing.xl },
  example: {
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radius.medium,
    borderWidth: 1,
    flexDirection: 'row',
    gap: spacing.md,
    justifyContent: 'space-between',
    minHeight: 48,
    padding: spacing.md,
  },
  exampleText: { color: colors.text, flex: 1, fontSize: 13, lineHeight: 19 },
  exampleArrow: { color: colors.accent, fontSize: 11, fontWeight: '700' },
  pressed: { opacity: 0.65 },
  composer: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radius.large,
    borderWidth: 1,
    marginHorizontal: spacing.md,
    marginBottom: spacing.sm,
    padding: spacing.sm,
  },
  composerInput: {
    color: colors.text,
    fontSize: 15,
    lineHeight: 22,
    maxHeight: 120,
    minHeight: 44,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    textAlignVertical: 'top',
  },
  composerActions: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing.sm,
    justifyContent: 'space-between',
    paddingTop: spacing.xs,
  },
  hint: { color: colors.textMuted, flex: 1, fontSize: 11, paddingLeft: spacing.xs },
});
