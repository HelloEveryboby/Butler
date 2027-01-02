import { Ionicons } from '@expo/vector-icons';
import Constants from 'expo-constants';
import type { ReactNode } from 'react';
import { useRouter } from 'expo-router';
import { Alert, Pressable, StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { StatusDot } from '../../components/StatusDot';
import { Text } from '../../components/Text';
import { PageScaffold } from '../../features/main/PageScaffold';
import { PROVIDER_LABELS } from '../../lib/labels';
import { packById } from '../../lib/packs';
import { useApp } from '../../state/AppProvider';
import { colors, radius, space } from '../../theme/tokens';

const version = Constants.expoConfig?.version ?? '0.1.0';

export default function MeScreen() {
  const router = useRouter();
  const { service, config, install, resetOnboarding } = useApp();

  const confirmReset = () => {
    Alert.alert(
      '重新运行安装向导？',
      '会保留已下载的资源，重新进入环境检测与必要配置。',
      [
        { text: '取消', style: 'cancel' },
        {
          text: '重新进入',
          onPress: () => {
            resetOnboarding();
            router.replace('/onboarding');
          },
        },
      ],
    );
  };

  return (
    <PageScaffold
      kicker="BUTLER · 我"
      title="我"
      subtitle="这台手机上的管家、资源与连接。"
      badge="部分可用"
    >
      <Card style={styles.profile}>
        <View style={styles.profileTop}>
          <View style={styles.seal}>
            <Text variant="title" color={colors.accent} style={styles.sealLetter}>
              B
            </Text>
          </View>
          <View style={styles.profileText}>
            <Text variant="heading">本机 Butler</Text>
            <Text variant="micro" color={colors.muted}>
              v{version} · {config.modelSource === 'local' ? '本地模型' : '云端模型'}
            </Text>
            <View style={styles.statusRow}>
              <StatusDot tone={service.running ? 'success' : 'warn'} />
              <Text variant="micro" color={service.running ? colors.success : colors.warn}>
                {service.running ? `内核在线 · ${service.url}` : '内核离线'}
              </Text>
            </View>
          </View>
        </View>
        <View style={styles.profileMeta}>
          <View style={styles.metaItem}>
            <Text variant="micro" color={colors.muted}>
              资源包
            </Text>
            <Text variant="small" style={styles.metaValue}>
              {install ? packById(install.packId).name : '未安装'}
            </Text>
          </View>
          <View style={styles.metaItem}>
            <Text variant="micro" color={colors.muted}>
              模型
            </Text>
            <Text variant="small" style={styles.metaValue} numberOfLines={1}>
              {PROVIDER_LABELS[config.modelSource]}
            </Text>
          </View>
        </View>
      </Card>

      <View style={styles.menu}>
        <MenuRow
          icon="server-outline"
          title="环境与资源"
          detail={service.running ? '内核在线，可重测与启动' : '检查设备、资源包与内核'}
          onPress={() => router.push('/environment')}
          right={<Badge label="可用" tone="success" />}
        />
        <MenuRow
          icon="key-outline"
          title="模型与密钥"
          detail="切换服务商、默认模型与连通性"
          onPress={() => router.push('/settings/llm')}
          right={<Badge label="可用" tone="success" />}
        />
        <MenuRow
          icon="pulse-outline"
          title="活动"
          detail="执行、确认与文件改动的时间线"
          onPress={() => router.push('/activity')}
          right={<Badge label="可用" tone="success" />}
        />
        <MenuRow
          icon="albums-outline"
          title="记忆"
          detail="Butler 记住的经验，可搜索与删除"
          onPress={() => router.push('/memory')}
          right={<Badge label="可用" tone="success" />}
        />
        <MenuRow
          icon="card-outline"
          title="花费"
          detail="按天、按模型、按任务的 token 与金额"
          onPress={() => router.push('/billing')}
          right={<Badge label="可用" tone="success" />}
        />
        <MenuRow
          icon="cube-outline"
          title="软件与隔离"
          detail="扫描、预演卸载，误删可还原"
          onPress={() => router.push('/software')}
          right={<Badge label="可用" tone="success" />}
        />
        <MenuRow
          icon="information-circle-outline"
          title="关于 Butler"
          detail={`版本 v${version} · 本地优先`}
          onPress={() =>
            Alert.alert(
              'Butler',
              `版本 v${version}\n内核：${service.running ? service.url : '离线'}\n工作目录：${config.workspaceDir || '未设置'}`,
            )
          }
        />
      </View>

      <Button label="重新运行安装向导" variant="secondary" onPress={confirmReset} fullWidth />
    </PageScaffold>
  );
}

function MenuRow({
  icon,
  title,
  detail,
  onPress,
  disabled,
  right,
}: {
  icon: keyof typeof Ionicons.glyphMap;
  title: string;
  detail: string;
  onPress?: () => void;
  disabled?: boolean;
  right?: ReactNode;
}) {
  return (
    <Pressable
      onPress={disabled ? undefined : onPress}
      accessibilityRole="button"
      style={({ pressed }) => [
        styles.menuRow,
        { opacity: disabled ? 0.55 : pressed ? 0.7 : 1 },
      ]}
    >
      <View style={styles.menuIcon}>
        <Ionicons name={icon} size={17} color={colors.accent} />
      </View>
      <View style={styles.menuText}>
        <Text variant="bodyStrong">{title}</Text>
        <Text variant="micro" color={colors.muted}>
          {detail}
        </Text>
      </View>
      {right}
      {!disabled && !right ? (
        <Ionicons name="chevron-forward" size={15} color={colors.faint} />
      ) : null}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  profile: {
    gap: space.lg,
  },
  profileTop: {
    flexDirection: 'row',
    gap: space.md,
    alignItems: 'center',
  },
  seal: {
    width: 54,
    height: 54,
    borderRadius: radius.md,
    backgroundColor: colors.accentSoft,
    borderWidth: 1,
    borderColor: colors.accentLine,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sealLetter: {
    fontSize: 28,
    lineHeight: 32,
  },
  profileText: {
    flex: 1,
    gap: 2,
  },
  statusRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    marginTop: 2,
  },
  profileMeta: {
    flexDirection: 'row',
    gap: space.lg,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
    paddingTop: space.md,
  },
  metaItem: {
    flex: 1,
    gap: 2,
  },
  metaValue: {
    fontWeight: '600',
  },
  menu: {
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 14,
    backgroundColor: colors.surface,
    overflow: 'hidden',
  },
  menuRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    paddingHorizontal: space.lg,
    paddingVertical: space.md,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.line,
  },
  menuIcon: {
    width: 32,
    height: 32,
    borderRadius: radius.md,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  menuText: {
    flex: 1,
    gap: 2,
  },
});
