import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { Text } from '../../components/Text';
import { colors, radius, space } from '../../theme/tokens';
import type { ChatMessage } from './useChatSession';

const STATUS_LABEL: Record<ChatMessage['status'], string> = {
  running: '正在做',
  waiting: '等你确认',
  done: '已完成',
  failed: '失败',
  stopped: '已停止',
};

const STATUS_TONE = {
  running: 'info',
  waiting: 'warn',
  done: 'success',
  failed: 'danger',
  stopped: 'neutral',
} as const;

interface Props {
  message: ChatMessage;
  onApprove: (id: string, approved: boolean) => void;
  approvalBusyId: string | null;
}

export function ChatMessageItem({ message, onApprove, approvalBusyId }: Props) {
  const [expanded, setExpanded] = useState(false);

  if (message.role === 'user') {
    return (
      <View style={styles.userRow}>
        <View style={styles.userBubble}>
          <Text variant="body" color={colors.paper}>
            {message.text}
          </Text>
        </View>
      </View>
    );
  }

  const steps = expanded ? message.steps : message.steps.slice(-3);
  const hidden = message.steps.length - steps.length;
  const active = message.status === 'running' || message.status === 'waiting';

  return (
    <Card style={styles.assistant}>
      <View style={styles.head}>
        <View style={styles.avatar}>
          <Text variant="micro" color={colors.accent} style={styles.avatarText}>
            B
          </Text>
        </View>
        <View style={styles.headText}>
          <Text variant="small" color={colors.inkSoft} style={styles.who}>
            Butler
          </Text>
          {message.steps.length > 0 ? (
            <Text variant="micro" color={colors.muted}>
              {message.steps.length} 个步骤
            </Text>
          ) : null}
        </View>
        <Badge label={STATUS_LABEL[message.status]} tone={STATUS_TONE[message.status]} />
      </View>

      {message.text ? (
        <Text variant="body" color={colors.ink} style={styles.result}>
          {message.text}
        </Text>
      ) : active ? (
        <View style={styles.working}>
          <ActivityIndicator size="small" color={colors.accent} />
          <Text variant="small" color={colors.muted}>
            {message.status === 'waiting' ? '有一件事需要你点头' : '正在处理'}
          </Text>
        </View>
      ) : null}

      {steps.length > 0 ? (
        <View style={styles.steps}>
          {steps.map((step, index) => (
            <View key={`${step.at}-${index}`} style={styles.step}>
              <View
                style={[
                  styles.stepDot,
                  step.kind === 'error' || step.kind === 'denied' ? styles.stepDotDanger : null,
                ]}
              />
              <View style={styles.stepBody}>
                <Text variant="small" color={colors.inkSoft}>
                  {step.title}
                </Text>
                {expanded && step.detail ? (
                  <Text variant="micro" color={colors.muted} style={styles.stepDetail}>
                    {step.detail}
                  </Text>
                ) : null}
              </View>
            </View>
          ))}
          {hidden > 0 || message.steps.length > 3 ? (
            <Pressable onPress={() => setExpanded((value) => !value)} hitSlop={6}>
              <Text variant="micro" color={colors.accent} style={styles.more}>
                {expanded ? '收起步骤' : `展开全部 ${message.steps.length} 个步骤`}
              </Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}

      {message.pending.map((action) => (
        <View key={action.id} style={styles.approval}>
          <View style={styles.approvalHead}>
            <Text variant="bodyStrong" style={styles.approvalTitle}>
              {action.summary || action.tool || '需要确认的动作'}
            </Text>
            {action.risk_label ? <Badge label={action.risk_label} tone="warn" /> : null}
          </View>
          <Text variant="small" color={colors.inkSoft}>
            {action.why || '这一步会真实执行，允许之后才会继续。'}
          </Text>
          <View style={styles.approvalActions}>
            <Button
              label="允许"
              size="sm"
              loading={approvalBusyId === action.id}
              disabled={Boolean(approvalBusyId) && approvalBusyId !== action.id}
              onPress={() => onApprove(action.id, true)}
            />
            <Button
              label="拒绝"
              size="sm"
              variant="secondary"
              disabled={Boolean(approvalBusyId)}
              onPress={() => onApprove(action.id, false)}
            />
          </View>
        </View>
      ))}

      {message.error ? (
        <Text variant="small" color={colors.danger}>
          {message.error}
        </Text>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  userRow: {
    alignItems: 'flex-end',
    paddingLeft: space['3xl'],
  },
  userBubble: {
    backgroundColor: colors.accent,
    borderRadius: radius.lg,
    borderBottomRightRadius: radius.sm,
    paddingHorizontal: space.lg,
    paddingVertical: space.md,
  },
  assistant: {
    gap: space.md,
    backgroundColor: colors.surface,
  },
  head: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
  },
  avatar: {
    width: 26,
    height: 26,
    borderRadius: radius.pill,
    backgroundColor: colors.accentSoft,
    borderWidth: 1,
    borderColor: colors.accentLine,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarText: {
    fontWeight: '700',
  },
  headText: {
    flex: 1,
    gap: 1,
  },
  who: {
    fontWeight: '600',
  },
  result: {
    lineHeight: 24,
  },
  working: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
  },
  steps: {
    gap: space.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
    paddingTop: space.md,
  },
  step: {
    flexDirection: 'row',
    gap: space.sm,
  },
  stepDot: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: colors.accent,
    marginTop: 7,
    flexShrink: 0,
  },
  stepDotDanger: {
    backgroundColor: colors.danger,
  },
  stepBody: {
    flex: 1,
    gap: 2,
  },
  stepDetail: {
    lineHeight: 17,
  },
  more: {
    marginLeft: 14,
    fontWeight: '600',
  },
  approval: {
    gap: space.sm,
    backgroundColor: colors.warnSoft,
    borderWidth: 1,
    borderColor: '#e5d3ad',
    borderRadius: radius.md,
    padding: space.md,
  },
  approvalHead: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.sm,
  },
  approvalTitle: {
    flex: 1,
  },
  approvalActions: {
    flexDirection: 'row',
    gap: space.sm,
  },
});
