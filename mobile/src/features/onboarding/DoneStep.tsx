import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { Text } from '../../components/Text';
import { formatBytes, maskToken } from '../../lib/format';
import { packById } from '../../lib/packs';
import { PROVIDER_LABELS } from '../../lib/labels';
import { colors, radius, space } from '../../theme/tokens';
import type {
  ButlerConfig,
  InstallSnapshot,
  ServiceRuntime,
} from '../../types';

interface Props {
  install: InstallSnapshot | null;
  config: ButlerConfig;
  token?: string;
  service: ServiceRuntime;
  onEnter: () => void;
}

export function DoneStep({ install, config, token, service, onEnter }: Props) {
  const pack = packById(install?.packId ?? 'standard');
  const fileCount = install?.items.length ?? 0;
  const size = install?.totalBytes ?? 0;

  const rows = [
    { label: '资源包', value: `${pack.name} · ${pack.sizeLabel}` },
    { label: '已下载', value: `${fileCount} 个文件 · ${formatBytes(size)}` },
    { label: '本机内核', value: service.running ? service.url : '未启动' },
    { label: '模型来源', value: `${PROVIDER_LABELS[config.modelSource]} · ${config.model}` },
    { label: '工作目录', value: config.workspaceDir },
    { label: '访问令牌', value: maskToken(token) },
  ];

  return (
    <>
      <View style={styles.hero}>
        <View style={styles.checkSeal}>
          <Ionicons name="checkmark" size={34} color={colors.accent} />
        </View>
        <Badge label="安装完成" tone="success" />
        <Text variant="display">管家已经就位</Text>
        <Text variant="body" color={colors.inkSoft}>
          内核在本机运行，记忆和文件留在设备上。接下来可以进入 Butler，从「今日」开始。
        </Text>
      </View>

      <Card style={styles.summary}>
        {rows.map((row, index) => (
          <View key={row.label} style={[styles.row, index > 0 && styles.rowBorder]}>
            <Text variant="small" color={colors.muted} style={styles.rowLabel}>
              {row.label}
            </Text>
            <Text
              variant={row.label === '工作目录' || row.label === '访问令牌' ? 'monoSmall' : 'small'}
              color={colors.ink}
              style={styles.rowValue}
              numberOfLines={2}
            >
              {row.value}
            </Text>
          </View>
        ))}
      </Card>

      <Card tone="alt" style={styles.note}>
        <Text variant="small" color={colors.inkSoft}>
          主界面的五个 Tab 目前是占位骨架，每页标注了 V2 要补的内容与对应接口。
          「我的 → 环境与资源」里可以随时重测环境、查看资源包和启动内核。
        </Text>
      </Card>

      <Button label="进入 Butler" onPress={onEnter} fullWidth />
    </>
  );
}

const styles = StyleSheet.create({
  hero: {
    gap: space.lg,
    paddingTop: space['2xl'],
    alignItems: 'flex-start',
  },
  checkSeal: {
    width: 74,
    height: 74,
    borderRadius: radius.pill,
    backgroundColor: colors.accentSoft,
    borderWidth: 1,
    borderColor: colors.accentLine,
    alignItems: 'center',
    justifyContent: 'center',
  },
  summary: {
    gap: 0,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: space.lg,
    paddingVertical: space.md,
  },
  rowBorder: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
  },
  rowLabel: {
    width: 76,
  },
  rowValue: {
    flex: 1,
    textAlign: 'right',
    fontWeight: '600',
  },
  note: {
    borderStyle: 'dashed',
  },
});
