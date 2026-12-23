import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Card } from '../../components/Card';
import { Skeleton } from '../../components/Skeleton';
import { Text } from '../../components/Text';
import { PageScaffold } from '../../features/main/PageScaffold';
import { PlaceholderBlock } from '../../features/main/PlaceholderBlock';
import { colors, radius, space } from '../../theme/tokens';

export default function ChatScreen() {
  return (
    <PageScaffold
      kicker="BUTLER · 对话"
      title="说一句，看它做了什么"
      subtitle="步骤、确认与结果都在同一条时间线上。"
    >
      <Card style={styles.conversation}>
        <View style={styles.bubbleRow}>
          <View style={styles.avatar}>
            <Text variant="micro" color={colors.accent} style={styles.avatarText}>
              B
            </Text>
          </View>
          <View style={styles.bubble}>
            <Text variant="body" color={colors.inkSoft}>
              今天要处理什么？
            </Text>
            <Text variant="micro" color={colors.muted}>
              说清楚目标就行。会动文件或花钱的动作，我会先停下来问你。
            </Text>
          </View>
        </View>

        <View style={styles.skeletonRows}>
          <Skeleton style={styles.skeletonWide} />
          <Skeleton style={styles.skeletonShort} />
          <Skeleton style={styles.skeletonWide} />
        </View>

        <View style={styles.composer}>
          <Text variant="small" color={colors.faint} style={styles.composerText}>
            对话输入将在 V2 接入
          </Text>
          <View style={styles.send}>
            <Ionicons name="arrow-up" size={16} color={colors.paper} />
          </View>
        </View>
        <View style={styles.endpoints}>
          <Badge label="ui/chat/start" tone="neutral" mono />
          <Badge label="ui/chat/poll" tone="neutral" mono />
          <Badge label="ui/chat/stop" tone="neutral" mono />
        </View>
      </Card>

      <PlaceholderBlock
        title="作业时间线"
        hint="每一步工具调用、确认卡、结果与花费，都从内核事件流读取。"
        endpoints={['ui/chat/start', 'ui/chat/poll']}
        lines={4}
      />
      <PlaceholderBlock
        title="历史会话"
        hint="最近的作业与结果，失败和停止同样保留。"
        endpoints={['ui/chat/history']}
        lines={3}
      />
      <PlaceholderBlock
        title="本次改动"
        hint="对话结束后显示改了哪些文件、能不能撤回。"
        endpoints={['activity/diff', 'activity/rewind']}
        lines={2}
      />
    </PageScaffold>
  );
}

const styles = StyleSheet.create({
  conversation: {
    gap: space.lg,
  },
  bubbleRow: {
    flexDirection: 'row',
    gap: space.sm,
    alignItems: 'flex-start',
  },
  avatar: {
    width: 30,
    height: 30,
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
  bubble: {
    flex: 1,
    gap: 3,
    backgroundColor: colors.surfaceAlt,
    borderRadius: radius.lg,
    padding: space.md,
  },
  skeletonRows: {
    gap: 8,
    opacity: 0.7,
  },
  skeletonWide: {
    width: '100%',
  },
  skeletonShort: {
    width: '58%',
  },
  composer: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.lg,
    paddingLeft: space.md,
    paddingRight: 5,
    paddingVertical: 5,
    backgroundColor: colors.surface,
  },
  composerText: {
    flex: 1,
  },
  send: {
    width: 32,
    height: 32,
    borderRadius: radius.md,
    backgroundColor: colors.faint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  endpoints: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
});
