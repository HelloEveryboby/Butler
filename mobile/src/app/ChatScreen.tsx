import React from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';

import { Icon } from '../components/Icon';
import { AppBar, IconButton, PageHeading, Screen } from '../components/layout';
import { Badge, Card, Placeholder, SectionTitle } from '../components/ui';
import { colors, font, radius, space } from '../theme/tokens';

const MESSAGES = [
  { id: 'm1', from: 'me', text: '帮我把昨天的打车费 38 块记到交通里' },
  { id: 'm2', from: 'ai', text: '记好了，已经写进本地账本：记账 · 交通 ¥38.00，账户微信。' },
  { id: 'm3', from: 'ai', text: '顺带提醒：这个月交通已经 ¥412，比上月多 23%。要不要月底提醒你复盘？' },
];

export function ChatScreen(): React.JSX.Element {
  return (
    <Screen
      header={
        <AppBar
          right={
            <IconButton name="plus" label="新建对话" onPress={undefined} />
          }
        />
      }
      contentStyle={styles.content}
    >
      <PageHeading
        eyebrow="占位页 · 会话骨架"
        title="和管家说说话"
        sub="这一版只搭消息流与输入区，模型调用、工具卡与流式输出在下一版接入。"
      />

      <Card style={styles.notice}>
        <Badge label="v1 骨架" tone="live" />
        <Text style={styles.noticeText}>
          下方消息为静态示例；发送入口先禁用，避免误以为已接通模型。
        </Text>
      </Card>

      <SectionTitle title="今天" meta="示例会话" />

      {MESSAGES.map((message) => {
        const mine = message.from === 'me';
        return (
          <View key={message.id} style={[styles.msg, mine ? styles.msgMe : null]}>
            <View style={[styles.avatar, mine ? null : styles.avatarAi]}>
              {mine ? (
                <Text style={styles.avatarText}>李</Text>
              ) : (
                <Icon name="cpu" size={14} color="#f2f7f3" />
              )}
            </View>
            <View style={[styles.bubble, mine ? styles.bubbleMe : styles.bubbleAi]}>
              <Text style={[styles.bubbleText, mine ? styles.bubbleTextMe : null]}>
                {message.text}
              </Text>
            </View>
          </View>
        );
      })}

      <View style={styles.composer}>
        <View style={styles.composerBox}>
          <Icon name="mic" size={17} color={colors.muted} />
          <TextInput
            style={styles.input}
            placeholder="对话接入后即可输入"
            placeholderTextColor="#a9a29a"
            editable={false}
          />
          <View style={styles.send}>
            <Icon name="arrow-up" size={15} color={colors.paper2} />
          </View>
        </View>
        <Text style={styles.composerHint}>POST /api/chat/messages · 尚未接入</Text>
      </View>

      <SectionTitle title="下一版" />
      <Placeholder title="对话能力">
        流式输出、工具调用卡（记账 / 日程 / 记忆）、语音输入与多会话切换。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  content: { paddingBottom: space(8) },
  notice: { flexDirection: 'row', alignItems: 'center', gap: 9 },
  noticeText: { flex: 1, fontFamily: font.body, fontSize: 11.5, color: colors.inkSoft, lineHeight: 17 },
  msg: { flexDirection: 'row', gap: 9, marginBottom: 15 },
  msgMe: { flexDirection: 'row-reverse' },
  avatar: {
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: colors.paper3,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarAi: { backgroundColor: colors.accent, borderColor: colors.accent },
  avatarText: { fontFamily: font.serif, fontSize: 12, color: colors.inkSoft },
  bubble: { maxWidth: '78%', paddingHorizontal: 13, paddingVertical: 10, borderRadius: 14 },
  bubbleAi: {
    backgroundColor: colors.paper2,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.line,
    borderTopLeftRadius: 5,
  },
  bubbleMe: { backgroundColor: colors.accent, borderTopRightRadius: 5 },
  bubbleText: { fontFamily: font.body, fontSize: 13.5, lineHeight: 21, color: colors.ink },
  bubbleTextMe: { color: '#f4faf6' },
  composer: { marginTop: space(2), gap: 6 },
  composerBox: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    height: 48,
    paddingHorizontal: 12,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.lineStrong,
    backgroundColor: colors.paper2,
  },
  input: { flex: 1, fontFamily: font.body, fontSize: 13.5, color: colors.ink, padding: 0 },
  send: {
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: colors.lineStrong,
    alignItems: 'center',
    justifyContent: 'center',
  },
  composerHint: { fontFamily: font.mono, fontSize: 9.5, color: colors.muted, textAlign: 'center' },
});
