import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { Button, Notice, StatusPill } from '@/components/ui';
import { isActiveJob } from '@/lib/conversation';
import type { ChatMessage } from '@/lib/types';
import { colors, radius, spacing } from '@/theme';

export function ChatMessageView({
  message,
  onRespond,
}: {
  message: ChatMessage;
  onRespond: (id: string, approved: boolean) => Promise<void>;
}) {
  const [expanded, setExpanded] = useState(false);
  const [responding, setResponding] = useState('');
  const [responseError, setResponseError] = useState('');

  if (message.role === 'user') {
    return (
      <View style={styles.userRow}>
        <View style={styles.userBubble}>
          <Text selectable style={styles.userText}>
            {message.content}
          </Text>
        </View>
      </View>
    );
  }

  const job = message.job;
  const steps = job?.steps ?? [];
  const visibleSteps = expanded ? steps.slice(-30) : steps.slice(-3);
  const pending = job?.pending ?? [];
  const active = isActiveJob(job) || message.status === 'sending';

  const respond = async (id: string, approved: boolean) => {
    setResponding(id);
    setResponseError('');
    try {
      await onRespond(id, approved);
    } catch (error) {
      setResponseError((error as Error).message);
    } finally {
      setResponding('');
    }
  };

  return (
    <View style={styles.assistantCard}>
      <View style={styles.agentHead}>
        <Text style={styles.agentName}>Butler</Text>
        <StatusPill status={job?.status ?? message.status} />
      </View>

      {active && !message.content ? (
        <View style={styles.working}>
          <ActivityIndicator color={colors.accent} size="small" />
          <Text style={styles.workingText}>
            {job?.status === 'waiting_confirm' ? '等待你的确认' : '正在处理'}
          </Text>
        </View>
      ) : null}

      {message.content ? (
        <Text selectable style={styles.content}>
          {message.content}
        </Text>
      ) : null}

      {pending.map((item) => (
        <View key={item.id} style={styles.approval}>
          <View style={styles.approvalHead}>
            <Text style={styles.approvalTitle}>{item.summary || `调用 ${item.tool}`}</Text>
            {item.risk_label ? <Text style={styles.risk}>{item.risk_label}</Text> : null}
          </View>
          <Text style={styles.approvalWhy}>
            {item.why || '这一步会真实执行，允许之后才会继续。'}
          </Text>
          <View style={styles.approvalActions}>
            <Button
              compact
              variant="primary"
              loading={responding === item.id}
              disabled={Boolean(responding)}
              onPress={() => void respond(item.id, true)}
            >
              允许
            </Button>
            <Button
              compact
              disabled={Boolean(responding)}
              onPress={() => void respond(item.id, false)}
            >
              拒绝
            </Button>
          </View>
        </View>
      ))}

      {responseError ? <Notice tone="danger">{responseError}</Notice> : null}
      {message.error ? <Notice tone="danger">{message.error}</Notice> : null}
      {!message.content && message.status === 'failed' && !message.error ? (
        <Text style={styles.muted}>这次没有完成。</Text>
      ) : null}

      {steps.length ? (
        <View style={styles.stepsBlock}>
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ expanded }}
            onPress={() => setExpanded((value) => !value)}
            style={styles.stepsToggle}
          >
            <Text style={styles.stepsTitle}>
              {expanded ? '收起执行步骤' : `执行步骤 ${steps.length}`}
            </Text>
            <Text style={styles.stepsChevron}>{expanded ? '—' : '+'}</Text>
          </Pressable>
          {active || expanded ? (
            <View style={styles.stepsList}>
              {visibleSteps.map((step, index) => (
                <View key={`${step.at}-${index}`} style={styles.step}>
                  <View
                    style={[
                      styles.stepDot,
                      step.kind === 'error' || step.kind === 'denied'
                        ? styles.stepDotDanger
                        : null,
                    ]}
                  />
                  <View style={styles.stepBody}>
                    <Text style={styles.stepTitle}>{step.title}</Text>
                    {expanded && step.detail ? (
                      <Text selectable style={styles.stepDetail}>
                        {step.detail}
                      </Text>
                    ) : null}
                  </View>
                </View>
              ))}
            </View>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  userRow: { alignItems: 'flex-end', marginBottom: spacing.md, paddingLeft: 48 },
  userBubble: {
    backgroundColor: colors.userBubble,
    borderRadius: radius.large,
    borderBottomRightRadius: spacing.xs,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
  },
  userText: { color: colors.white, fontSize: 15, lineHeight: 23 },
  assistantCard: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radius.large,
    borderTopLeftRadius: spacing.xs,
    borderWidth: 1,
    gap: spacing.md,
    marginBottom: spacing.md,
    marginRight: 20,
    padding: spacing.lg,
  },
  agentHead: { alignItems: 'center', flexDirection: 'row', justifyContent: 'space-between' },
  agentName: { color: colors.text, fontSize: 12, fontWeight: '700', letterSpacing: 0.8 },
  working: { alignItems: 'center', flexDirection: 'row', gap: spacing.sm },
  workingText: { color: colors.textMuted, fontSize: 13 },
  content: { color: colors.text, fontSize: 15, lineHeight: 24 },
  muted: { color: colors.textMuted, fontSize: 14 },
  approval: {
    backgroundColor: colors.warningSoft,
    borderColor: '#E7D4AF',
    borderRadius: radius.medium,
    borderWidth: 1,
    gap: spacing.sm,
    padding: spacing.md,
  },
  approvalHead: { alignItems: 'flex-start', flexDirection: 'row', gap: spacing.sm },
  approvalTitle: { color: colors.text, flex: 1, fontSize: 14, fontWeight: '600', lineHeight: 20 },
  risk: { color: colors.warning, fontSize: 11, fontWeight: '700' },
  approvalWhy: { color: colors.textMuted, fontSize: 12, lineHeight: 18 },
  approvalActions: { flexDirection: 'row', gap: spacing.sm },
  stepsBlock: { borderTopColor: colors.border, borderTopWidth: 1, paddingTop: spacing.sm },
  stepsToggle: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-between',
    minHeight: 32,
  },
  stepsTitle: { color: colors.textMuted, fontSize: 12, fontWeight: '600' },
  stepsChevron: { color: colors.accent, fontSize: 16 },
  stepsList: { gap: spacing.md, paddingTop: spacing.sm },
  step: { flexDirection: 'row', gap: spacing.sm },
  stepDot: {
    backgroundColor: colors.accent,
    borderRadius: 3,
    height: 6,
    marginTop: 7,
    width: 6,
  },
  stepDotDanger: { backgroundColor: colors.danger },
  stepBody: { flex: 1, gap: spacing.xs },
  stepTitle: { color: colors.textMuted, fontSize: 12, lineHeight: 18 },
  stepDetail: { color: colors.textMuted, fontSize: 11, lineHeight: 17 },
});
