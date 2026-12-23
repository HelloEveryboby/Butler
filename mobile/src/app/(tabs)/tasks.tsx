import { StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Card } from '../../components/Card';
import { Skeleton } from '../../components/Skeleton';
import { Text } from '../../components/Text';
import { PageScaffold } from '../../features/main/PageScaffold';
import { PlaceholderBlock } from '../../features/main/PlaceholderBlock';
import { colors, space } from '../../theme/tokens';

export default function TasksScreen() {
  return (
    <PageScaffold
      kicker="BUTLER · 任务"
      title="任务"
      subtitle="定时任务、运行记录和证据。失败不会消失。"
    >
      <View style={styles.modeRow}>
        <View style={styles.modeActive}>
          <Text variant="small" color={colors.accentInk} style={styles.modeText}>
            计划任务
          </Text>
          <Text variant="monoSmall" color={colors.accent}>
            0
          </Text>
        </View>
        <View style={styles.mode}>
          <Text variant="small" color={colors.muted}>
            运行记录
          </Text>
          <Text variant="monoSmall" color={colors.faint}>
            0
          </Text>
        </View>
      </View>

      <Card style={styles.empty}>
        <Text variant="subheading">还没有定时任务</Text>
        <Text variant="small" color={colors.muted}>
          V2 会支持每天 / 工作日 / 每周 / 只做一次 / 每隔 N 分钟五种形态。
        </Text>
        <View style={styles.rows}>
          {[1, 2, 3].map((item) => (
            <View key={item} style={styles.row}>
              <Skeleton style={styles.dot} />
              <View style={styles.rowText}>
                <Skeleton style={styles.lineWide} />
                <Skeleton style={styles.lineShort} />
              </View>
            </View>
          ))}
        </View>
      </Card>

      <PlaceholderBlock
        title="任务定义"
        hint="下次什么时候跑、上次结果、执行策略，一屏看完。"
        endpoints={['schedule/meta', 'schedule/list', 'schedule/get']}
        lines={2}
      />
      <PlaceholderBlock
        title="运行记录"
        hint="每次运行的状态、耗时、输出与证据条数。"
        endpoints={['schedule/runs']}
        lines={3}
      />
      <PlaceholderBlock
        title="控制"
        hint="暂停、恢复、立即跑一次、删除任务。"
        endpoints={['schedule/control', 'schedule/run_now']}
        lines={2}
      />
      <PlaceholderBlock
        title="新建任务"
        hint="只暴露五种常见重复方式，其余参数留给命令行。"
        endpoints={['schedule/create', 'schedule/update']}
        lines={2}
      />
    </PageScaffold>
  );
}

const styles = StyleSheet.create({
  modeRow: {
    flexDirection: 'row',
    gap: space.sm,
  },
  modeActive: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
    borderRadius: 10,
    backgroundColor: colors.accentSoft,
    borderWidth: 1,
    borderColor: colors.accentLine,
  },
  mode: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
    borderRadius: 10,
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.line,
  },
  modeText: {
    fontWeight: '600',
  },
  empty: {
    gap: space.sm,
  },
  rows: {
    gap: space.md,
    marginTop: space.md,
  },
  row: {
    flexDirection: 'row',
    gap: space.md,
    alignItems: 'center',
  },
  dot: {
    width: 26,
    height: 26,
    borderRadius: 13,
  },
  rowText: {
    flex: 1,
    gap: 6,
  },
  lineWide: {
    width: '82%',
  },
  lineShort: {
    width: '48%',
  },
});
