import { StyleSheet, View } from 'react-native';
import { Card } from '../../components/Card';
import { Skeleton } from '../../components/Skeleton';
import { Text } from '../../components/Text';
import { PageScaffold } from '../../features/main/PageScaffold';
import { PlaceholderBlock } from '../../features/main/PlaceholderBlock';
import { formatDateLong } from '../../lib/format';
import { colors, space } from '../../theme/tokens';

const stats = [
  { label: '等你确认', value: '0' },
  { label: '正在做', value: '0' },
  { label: '今天完成', value: '0' },
];

export default function TodayScreen() {
  return (
    <PageScaffold
      kicker="BUTLER · 今日"
      title="今天"
      subtitle={formatDateLong()}
    >
      <Card style={styles.overview}>
        <View style={styles.stats}>
          {stats.map((stat) => (
            <View key={stat.label} style={styles.stat}>
              <Text variant="monoLarge" color={colors.ink} style={styles.statValue}>
                {stat.value}
              </Text>
              <Text variant="micro" color={colors.muted}>
                {stat.label}
              </Text>
            </View>
          ))}
        </View>
        <View style={styles.overviewFoot}>
          <Skeleton style={styles.footLine} />
          <Text variant="micro" color={colors.faint}>
            V2 接入 ui/today 后显示真实待办与花费
          </Text>
        </View>
      </Card>

      <PlaceholderBlock
        title="等你确认"
        hint="改文件、执行命令、花钱这类动作会先停在这里，等你点头。"
        endpoints={['ui/approvals/list', 'ui/approvals/respond']}
        lines={3}
      />
      <PlaceholderBlock
        title="正在做"
        hint="后台作业的步骤时间线、当前工具与停止入口。"
        endpoints={['ui/chat/poll', 'ui/chat/stop']}
        lines={4}
      />
      <PlaceholderBlock
        title="今天的结果"
        hint="已完成、失败与停止的作业都会留在这里，不隐藏失败。"
        endpoints={['ui/today']}
        lines={3}
      />
      <PlaceholderBlock
        title="接下来"
        hint="定时任务的下一次运行、上次结果与执行策略。"
        endpoints={['schedule/list', 'schedule/runs']}
        lines={2}
      />
    </PageScaffold>
  );
}

const styles = StyleSheet.create({
  overview: {
    gap: space.lg,
  },
  stats: {
    flexDirection: 'row',
    gap: space.lg,
  },
  stat: {
    flex: 1,
    gap: 2,
  },
  statValue: {
    fontSize: 30,
    lineHeight: 36,
  },
  overviewFoot: {
    gap: space.sm,
  },
  footLine: {
    width: '74%',
  },
});
