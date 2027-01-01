import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import {
  FlatList,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  StyleSheet,
  TextInput,
  View,
} from 'react-native';
import { Badge } from '../../components/Badge';
import { Card } from '../../components/Card';
import { Notice } from '../../components/Notice';
import { Screen } from '../../components/Screen';
import { StatusDot } from '../../components/StatusDot';
import { Text } from '../../components/Text';
import { ChatMessageItem } from '../../features/chat/ChatMessageItem';
import { useChatSession } from '../../features/chat/useChatSession';
import { getBootstrap, type BootstrapExample } from '../../services/coreClient';
import { useApp } from '../../state/AppProvider';
import { colors, layout, radius, space } from '../../theme/tokens';

const FALLBACK_EXAMPLES: BootstrapExample[] = [
  {
    title: '整理下载文件夹',
    text: '把下载文件夹里最近 7 天的文件按类型分好，先给我一份清单和将要移动的目的地。',
    why: '会写文件，先看清单再放行',
  },
  {
    title: '会议录音变待办',
    text: '把这段录音转成文字，抽出谁在什么时候要做什么，写成待办清单。',
  },
  {
    title: '这个月花了多少',
    text: '看看这个月我在模型上花了多少钱，哪些任务最费。',
  },
];

export default function ChatScreen() {
  const router = useRouter();
  const { service, config } = useApp();
  const { messages, busy, error, approvalBusyId, send, stop, approve, reset } = useChatSession();
  const [draft, setDraft] = useState('');
  const [examples, setExamples] = useState<BootstrapExample[]>(FALLBACK_EXAMPLES);
  const listRef = useRef<FlatList>(null);

  useEffect(() => {
    let mounted = true;
    void getBootstrap()
      .then((payload) => {
        if (mounted && payload.examples?.length) setExamples(payload.examples.slice(0, 3));
      })
      .catch(() => {
        // 内核不在线时保留本地示例，界面不空着。
      });
    return () => {
      mounted = false;
    };
  }, []);

  const canSend = service.running && !busy && draft.trim().length > 0;

  const submit = () => {
    const text = draft.trim();
    if (!text || busy) return;
    setDraft('');
    void send(text);
  };

  return (
    <Screen edges={['top']}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <View style={styles.header}>
          <View style={styles.headerText}>
            <Text variant="label" color={colors.muted}>
              BUTLER · 对话
            </Text>
            <Text variant="title">说一句，看它做了什么</Text>
            <View style={styles.statusRow}>
              <StatusDot tone={service.running ? 'success' : 'warn'} />
              <Text variant="micro" color={service.running ? colors.success : colors.warn}>
                {service.running ? '内核在线' : '内核离线'}
              </Text>
              <Text variant="micro" color={colors.faint}>
                ·
              </Text>
              <Badge
                label={config.modelSource === 'local' ? '本地模型' : config.model}
                tone="neutral"
                mono
              />
            </View>
          </View>
          <Pressable
            onPress={reset}
            disabled={busy || messages.length === 0}
            accessibilityRole="button"
            style={({ pressed }) => [
              styles.newButton,
              { opacity: busy || messages.length === 0 ? 0.4 : pressed ? 0.6 : 1 },
            ]}
          >
            <Ionicons name="add" size={15} color={colors.accentInk} />
            <Text variant="small" color={colors.accentInk} style={styles.newLabel}>
              新对话
            </Text>
          </Pressable>
        </View>

        {!service.running ? (
          <View style={styles.noticeWrap}>
            <Notice
              tone="warn"
              action={
                <Pressable onPress={() => router.push('/environment')} hitSlop={6}>
                  <Text variant="small" color={colors.warn} style={styles.link}>
                    去启动环境
                  </Text>
                </Pressable>
              }
            >
              内核还没在线。鱼缸已经摆好，但水还没灌满——启动后就能对话。
            </Notice>
          </View>
        ) : null}

        {error ? (
          <View style={styles.noticeWrap}>
            <Notice tone="danger">{error}</Notice>
          </View>
        ) : null}

        <FlatList
          ref={listRef}
          data={messages}
          keyExtractor={(item) => item.id}
          contentContainerStyle={styles.thread}
          keyboardShouldPersistTaps="handled"
          onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
          renderItem={({ item }) => (
            <ChatMessageItem
              message={item}
              onApprove={approve}
              approvalBusyId={approvalBusyId}
            />
          )}
          ListEmptyComponent={
            <View style={styles.empty}>
              <Card style={styles.intro}>
                <Text variant="subheading">今天要处理什么？</Text>
                <Text variant="small" color={colors.muted} style={styles.introText}>
                  说清楚目标就行。会动文件、执行命令或花钱的动作，Butler 会先停下来问你。
                </Text>
              </Card>
              <Text variant="label" color={colors.muted} style={styles.examplesLabel}>
                可以这样开始
              </Text>
              <View style={styles.examples}>
                {examples.map((example) => (
                  <Pressable
                    key={example.title}
                    onPress={() => setDraft(example.text)}
                    accessibilityRole="button"
                    style={({ pressed }) => [styles.example, { opacity: pressed ? 0.7 : 1 }]}
                  >
                    <View style={styles.exampleText}>
                      <Text variant="small" color={colors.ink}>
                        {example.title}
                      </Text>
                      {example.why ? (
                        <Text variant="micro" color={colors.muted}>
                          {example.why}
                        </Text>
                      ) : null}
                    </View>
                    <Ionicons name="arrow-forward" size={14} color={colors.accent} />
                  </Pressable>
                ))}
              </View>
            </View>
          }
        />

        <View style={styles.composerWrap}>
          <View style={styles.composer}>
            <TextInput
              value={draft}
              onChangeText={setDraft}
              placeholder={busy ? 'Butler 正在处理上一件事…' : '说一件要做的事'}
              placeholderTextColor={colors.faint}
              multiline
              editable={!busy}
              maxLength={4000}
              style={styles.input}
              accessibilityLabel="对话输入"
            />
            {busy ? (
              <Pressable
                onPress={() => void stop()}
                accessibilityRole="button"
                accessibilityLabel="停止"
                hitSlop={6}
                style={({ pressed }) => [styles.action, styles.stop, { opacity: pressed ? 0.7 : 1 }]}
              >
                <Ionicons name="stop" size={15} color={colors.danger} />
              </Pressable>
            ) : (
              <Pressable
                onPress={submit}
                disabled={!canSend}
                accessibilityRole="button"
                accessibilityLabel="发送"
                hitSlop={6}
                style={({ pressed }) => [
                  styles.action,
                  canSend ? styles.send : styles.sendDisabled,
                  { opacity: pressed && canSend ? 0.75 : 1 },
                ]}
              >
                <Ionicons name="arrow-up" size={17} color={colors.paper} />
              </Pressable>
            )}
          </View>
          <Text variant="micro" color={colors.faint} style={styles.hint}>
            {busy
              ? '执行中可以随时停止；已完成的步骤会保留。'
              : '消息只发给你手机上的 Butler 内核。'}
          </Text>
        </View>
      </KeyboardAvoidingView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.md,
    paddingHorizontal: layout.gutter,
    paddingTop: space.lg,
    paddingBottom: space.md,
  },
  headerText: {
    flex: 1,
    gap: space.xs,
  },
  statusRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginTop: 2,
  },
  newButton: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: space.md,
    paddingVertical: 7,
    borderRadius: radius.pill,
    backgroundColor: colors.accentSoft,
    borderWidth: 1,
    borderColor: colors.accentLine,
  },
  newLabel: {
    fontWeight: '600',
  },
  noticeWrap: {
    paddingHorizontal: layout.gutter,
    paddingBottom: space.sm,
  },
  link: {
    fontWeight: '600',
  },
  thread: {
    flexGrow: 1,
    gap: space.md,
    paddingHorizontal: layout.gutter,
    paddingBottom: space.xl,
    width: '100%',
    maxWidth: layout.maxWidth,
    alignSelf: 'center',
  },
  empty: {
    flex: 1,
    gap: space.lg,
    paddingTop: space.sm,
  },
  intro: {
    gap: space.xs,
    backgroundColor: colors.surfaceAlt,
  },
  introText: {
    lineHeight: 21,
  },
  examplesLabel: {
    marginTop: space.xs,
  },
  examples: {
    gap: space.sm,
  },
  example: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.md,
    paddingHorizontal: space.lg,
    paddingVertical: space.md,
  },
  exampleText: {
    flex: 1,
    gap: 2,
  },
  composerWrap: {
    gap: space.xs,
    paddingHorizontal: layout.gutter,
    paddingTop: space.sm,
    paddingBottom: space.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
    backgroundColor: colors.paper,
  },
  composer: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: space.sm,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.lineStrong,
    borderRadius: radius.lg,
    paddingLeft: space.md,
    paddingRight: 5,
    paddingVertical: 5,
  },
  input: {
    flex: 1,
    maxHeight: 120,
    minHeight: 44,
    paddingVertical: space.sm,
    fontSize: 17,
    lineHeight: 22,
    color: colors.ink,
  },
  action: {
    width: 36,
    height: 36,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  send: {
    backgroundColor: colors.accentFill,
  },
  sendDisabled: {
    backgroundColor: colors.faint,
  },
  stop: {
    backgroundColor: colors.dangerSoft,
    borderWidth: 1,
    borderColor: '#e5c3be',
  },
  hint: {
    textAlign: 'center',
  },
});
