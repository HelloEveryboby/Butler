import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { Text } from '../../components/Text';
import { colors, radius, space } from '../../theme/tokens';

interface Props {
  onNext: () => void;
}

const facts = [
  {
    icon: 'cube-outline' as const,
    title: '会安装什么',
    body: 'Python 内核、基础技能和你选择的模型资源包。装好后在手机本地运行。',
  },
  {
    icon: 'archive-outline' as const,
    title: '需要多少空间',
    body: '轻量 480 MB 起，标准 1.2 GB，完整 2.8 GB；安装前会检查剩余空间。',
  },
  {
    icon: 'shield-checkmark-outline' as const,
    title: '数据去哪',
    body: '记忆、文件和对话记录只写入本机应用目录，不上传。接入云端模型时只发送必要上下文。',
  },
];

export function WelcomeStep({ onNext }: Props) {
  return (
    <>
      <View style={styles.hero}>
        <View style={styles.seal}>
          <Text variant="title" color={colors.accent} style={styles.sealLetter}>
            B
          </Text>
          <View style={styles.sealRule} />
          <Text variant="micro" color={colors.accent} style={styles.sealCaption}>
            LOCAL
          </Text>
        </View>
        <Badge label="本机安装 · 数据不出设备" tone="accent" />
        <Text variant="display">你的管家，住在你自己的手机里</Text>
        <Text variant="body" color={colors.inkSoft} style={styles.lead}>
          这是一个本地优先的智能管家。装好之后，内核、记忆和文件都在本机运行；
          只有你主动接入云端模型时，对话才会离开设备。
        </Text>
      </View>

      <View style={styles.facts}>
        {facts.map((fact) => (
          <View key={fact.title} style={styles.fact}>
            <View style={styles.factIcon}>
              <Ionicons name={fact.icon} size={17} color={colors.accent} />
            </View>
            <View style={styles.factText}>
              <Text variant="bodyStrong">{fact.title}</Text>
              <Text variant="small" color={colors.muted} style={styles.factBody}>
                {fact.body}
              </Text>
            </View>
          </View>
        ))}
      </View>

      <Card tone="alt" style={styles.note}>
        <Text variant="small" color={colors.inkSoft}>
          首次安装需要下载资源，建议在 Wi-Fi 环境下进行。安装过程中可以暂停，之后从断点继续。
        </Text>
      </Card>

      <View style={styles.footerBlock}>
        <Button label="开始环境检测" onPress={onNext} fullWidth />
        <Text variant="micro" color={colors.faint} align="center">
          继续即表示你了解：接入云端模型时，对话内容会发送给对应服务商。
        </Text>
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  hero: {
    gap: space.lg,
    paddingTop: space.lg,
  },
  seal: {
    width: 78,
    height: 92,
    borderWidth: 1,
    borderColor: colors.accentLine,
    borderRadius: radius.md,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 4,
  },
  sealLetter: {
    fontSize: 34,
    lineHeight: 38,
  },
  sealRule: {
    width: 24,
    height: 1,
    backgroundColor: colors.accentLine,
  },
  sealCaption: {
    letterSpacing: 2,
    fontWeight: '600',
  },
  lead: {
    maxWidth: 440,
  },
  facts: {
    gap: space.lg,
  },
  fact: {
    flexDirection: 'row',
    gap: space.md,
    alignItems: 'flex-start',
  },
  factIcon: {
    width: 34,
    height: 34,
    borderRadius: radius.pill,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 1,
  },
  factText: {
    flex: 1,
    gap: 2,
  },
  factBody: {
    lineHeight: 20,
  },
  note: {
    borderStyle: 'dashed',
  },
  footerBlock: {
    gap: space.md,
    paddingTop: space.sm,
  },
});
