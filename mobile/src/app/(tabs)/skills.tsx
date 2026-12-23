import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Card } from '../../components/Card';
import { Skeleton } from '../../components/Skeleton';
import { Text } from '../../components/Text';
import { PageScaffold } from '../../features/main/PageScaffold';
import { colors, radius, space } from '../../theme/tokens';

const skills = [
  { name: '计算器', icon: 'calculator-outline' as const, note: '基础运算与单位换算' },
  { name: '记账', icon: 'wallet-outline' as const, note: '支出记录与月度汇总' },
  { name: '习惯打卡', icon: 'checkbox-outline' as const, note: '连续天数与提醒' },
  { name: '文本分析', icon: 'document-text-outline' as const, note: '摘要、关键词与改写' },
  { name: '记忆', icon: 'sparkles-outline' as const, note: '本机记忆条目与导出' },
  { name: '像素宠物', icon: 'paw-outline' as const, note: '陪伴与状态展示' },
];

export default function SkillsScreen() {
  return (
    <PageScaffold
      kicker="BUTLER · 技能"
      title="技能"
      subtitle="一个文件夹 = 一个技能，装好即用，也可以随时停用。"
    >
      <View style={styles.grid}>
        {skills.map((skill) => (
          <Card key={skill.name} style={styles.skill}>
            <View style={styles.skillHead}>
              <View style={styles.iconWrap}>
                <Ionicons name={skill.icon} size={16} color={colors.accent} />
              </View>
              <Badge label="V2" tone="neutral" />
            </View>
            <Text variant="bodyStrong">{skill.name}</Text>
            <Text variant="micro" color={colors.muted}>
              {skill.note}
            </Text>
            <Skeleton style={styles.skeleton} />
          </Card>
        ))}
      </View>

      <Card tone="alt" style={styles.note}>
        <Text variant="small" color={colors.inkSoft}>
          V2 接入后这里会显示技能状态、版本、权限和运行入口；停用技能不会删除技能数据。
        </Text>
        <View style={styles.endpoints}>
          <Badge label="skills/list" tone="neutral" mono />
          <Badge label="skills/toggle" tone="neutral" mono />
          <Badge label="skills/run" tone="neutral" mono />
        </View>
      </Card>
    </PageScaffold>
  );
}

const styles = StyleSheet.create({
  grid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: space.md,
  },
  skill: {
    flexGrow: 1,
    flexBasis: '46%',
    minWidth: 150,
    gap: space.xs,
  },
  skillHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: space.xs,
  },
  iconWrap: {
    width: 30,
    height: 30,
    borderRadius: radius.md,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  skeleton: {
    width: '72%',
    marginTop: space.sm,
  },
  note: {
    borderStyle: 'dashed',
    gap: space.sm,
  },
  endpoints: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
});
