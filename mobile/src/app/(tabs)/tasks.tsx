import { useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Card } from '../../components/Card';
import { Text } from '../../components/Text';
import { PageScaffold } from '../../features/main/PageScaffold';
import { SegmentedControl } from '../../components/SegmentedControl';
import { colors, space } from '../../theme/tokens';

type Tab = 'plan' | 'runs';

export default function TasksScreen() {
  const [tab, setTab] = useState<Tab>('plan');

  return (
    <PageScaffold
      kicker="BUTLER · 任务"
      title="任务"
      subtitle="定时任务与运行记录会在这里汇总。"
      badge="待接入"
    >
      <SegmentedControl
        value={tab}
        onChange={setTab}
        options={[
          { value: 'plan', label: '计划任务', hint: '0' },
          { value: 'runs', label: '运行记录', hint: '0' },
        ]}
      />

      <Card style={styles.empty}>
        <View style={styles.emptyHead}>
          <Text variant="subheading">
            {tab === 'plan' ? '还没有定时任务' : '还没有运行记录'}
          </Text>
          <Badge label="空" tone="neutral" />
        </View>
        <Text variant="small" color={colors.muted}>
          {tab === 'plan'
            ? '手机端还没接上定时任务列表。内核已能执行计划任务，接入后这里会显示下次运行时间与执行策略。'
            : '任务运行过之后，每次的状态、耗时和输出都会记录在这里；失败不会自动消失。'}
        </Text>
      </Card>

      <Card tone="alt" style={styles.note}>
        <Text variant="small" color={colors.inkSoft}>
          现在可以先用对话让 Butler 立刻做一件事；定时执行需要等这一层接上内核的任务接口。
        </Text>
      </Card>
    </PageScaffold>
  );
}

const styles = StyleSheet.create({
  empty: {
    gap: space.sm,
  },
  emptyHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: space.md,
  },
  note: {
    borderStyle: 'dashed',
  },
});
