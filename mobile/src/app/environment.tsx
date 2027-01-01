import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { Card } from '../components/Card';
import { CheckRow } from '../components/CheckRow';
import { StatusDot } from '../components/StatusDot';
import { Text } from '../components/Text';
import { formatBytes } from '../lib/format';
import { packById } from '../lib/packs';
import { applyEnvironmentFix, runEnvironmentChecks } from '../services/environment';
import { startService } from '../services/coreService';
import { workspaceRoot } from '../services/downloader';
import { useApp } from '../state/AppProvider';
import { colors, layout, radius, space } from '../theme/tokens';
import type { EnvironmentCheck, FixKind } from '../types';

export default function EnvironmentScreen() {
  const router = useRouter();
  const { service, setService, config, install, token, setToken } = useApp();
  const [checks, setChecks] = useState<EnvironmentCheck[]>([]);
  const [running, setRunning] = useState(false);
  const [fixing, setFixing] = useState<FixKind | null>(null);
  const [starting, setStarting] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const run = useCallback(async () => {
    setRunning(true);
    try {
      setChecks(await runEnvironmentChecks());
    } catch (error) {
      Alert.alert('检测失败', error instanceof Error ? error.message : '无法读取设备状态');
    } finally {
      setRunning(false);
    }
  }, []);

  useEffect(() => {
    void run();
  }, [run]);

  const fix = async (kind: FixKind) => {
    setFixing(kind);
    try {
      setNote(await applyEnvironmentFix(kind));
    } finally {
      setFixing(null);
      await run();
    }
  };

  const start = async () => {
    setStarting(true);
    try {
      const runtime = await startService({
        workspace: config.workspaceDir || workspaceRoot(),
        config,
        token,
        restart: service.running,
      });
      setService(runtime);
      if (runtime.token) setToken(runtime.token);
      if (!runtime.running) {
        Alert.alert('内核没有启动', runtime.detail || '请查看终端日志。');
      }
    } finally {
      setStarting(false);
    }
  };

  const pack = install ? packById(install.packId) : null;
  const blocking = checks.filter((check) => check.status === 'fail' && check.blocking).length;

  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <View style={styles.topBar}>
        <Pressable onPress={() => router.back()} style={styles.back} accessibilityRole="button">
          <Ionicons name="arrow-back" size={18} color={colors.inkSoft} />
        </Pressable>
        <Text variant="label" color={colors.muted}>
          我的 · 二级页
        </Text>
        <View style={styles.backPlaceholder} />
      </View>

      <ScrollView contentContainerStyle={styles.content} showsVerticalScrollIndicator={false}>
        <View style={styles.inner}>
          <View style={styles.head}>
            <Text variant="title">环境与资源</Text>
            <Text variant="small" color={colors.muted}>
              设备状态、已安装资源和本机内核。这里的检测与启动都会真实执行。
            </Text>
          </View>

          <Card style={styles.section}>
            <View style={styles.sectionHead}>
              <Text variant="subheading">本机内核</Text>
              <Badge
                label={service.running ? '在线' : '离线'}
                tone={service.running ? 'success' : 'warn'}
              />
            </View>
            <View style={styles.serviceRow}>
              <StatusDot tone={service.running ? 'success' : 'warn'} />
              <View style={styles.serviceText}>
                <Text variant="mono" color={service.running ? colors.success : colors.warn}>
                  {service.url}
                </Text>
                <Text variant="micro" color={colors.muted}>
                  {service.running
                    ? service.embedded
                      ? '内嵌 Python 内核（Chaquopy）'
                      : '外部本机内核（开发预览）'
                    : service.detail || '尚未启动'}
                </Text>
              </View>
            </View>
            <View style={styles.actions}>
              <Button
                label={service.running ? '重启内核' : '启动内核'}
                onPress={() => void start()}
                loading={starting}
                size="sm"
                variant="secondary"
              />
              <Button
                label="重新检测"
                onPress={() => void run()}
                loading={running}
                size="sm"
                variant="ghost"
              />
            </View>
            {note ? (
              <Text variant="micro" color={colors.muted}>
                {note}
              </Text>
            ) : null}
          </Card>

          <Card style={styles.section}>
            <View style={styles.sectionHead}>
              <Text variant="subheading">已安装资源</Text>
              <Badge
                label={pack ? pack.name : '未安装'}
                tone={pack ? 'accent' : 'neutral'}
              />
            </View>
            {install && pack ? (
              <>
                <Row label="资源包" value={`${pack.name} · ${pack.sizeLabel}`} />
                <Row label="文件" value={`${install.items.length} 个`} />
                <Row
                  label="已下载"
                  value={formatBytes(install.totalBytes ?? install.items.reduce((s, i) => s + i.file.bytes, 0))}
                />
                <Row label="清单版本" value={install.manifestVersion || '未知'} mono />
                <Row
                  label="安装状态"
                  value={install.phase === 'done' ? '已完成' : install.phase}
                />
              </>
            ) : (
              <Text variant="small" color={colors.muted}>
                还没有安装资源包。重新运行安装向导可以下载。
              </Text>
            )}
          </Card>

          <Card style={styles.section}>
            <View style={styles.sectionHead}>
              <View>
                <Text variant="subheading">运行环境</Text>
                <Text variant="micro" color={colors.muted}>
                  Node.js、C/C++ 工具链等按需下载；Python 已随应用内置。
                </Text>
              </View>
              <Badge label="按需" tone="neutral" />
            </View>
            <Button
              label="管理运行时"
              size="sm"
              variant="secondary"
              onPress={() => router.push('/runtimes')}
              fullWidth
            />
          </Card>

          <View style={styles.checksHead}>
            <View>
              <Text variant="subheading">环境检测</Text>
              <Text variant="micro" color={colors.muted}>
                {running
                  ? '正在读取设备状态…'
                  : blocking > 0
                    ? `${blocking} 项失败，需要处理`
                    : '没有阻断项'}
              </Text>
            </View>
            <Button label="重测" size="sm" variant="ghost" onPress={() => void run()} disabled={running} />
          </View>

          <View style={styles.list}>
            {checks.map((check, index) => (
              <View key={check.id} style={[styles.item, index > 0 && styles.itemBorder]}>
                <CheckRow
                  title={check.title}
                  detail={check.detail}
                  measured={check.measured}
                  status={check.status}
                  fixLabel={check.fix?.label}
                  onFix={check.fix ? () => void fix(check.fix!.kind) : undefined}
                  fixing={fixing === check.fix?.kind}
                />
              </View>
            ))}
          </View>

          <Card tone="alt" style={styles.section}>
            <Text variant="small" color={colors.inkSoft}>
              安装向导里的环境检测、资源下载、断点续传和内核启动都走真实实现；
              主界面五个 Tab 已接上内核，未接入的部分会明确标注，不再用骨架屏冒充数据。
            </Text>
          </Card>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

function Row({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <View style={styles.row}>
      <Text variant="small" color={colors.muted}>
        {label}
      </Text>
      <Text
        variant={mono ? 'monoSmall' : 'small'}
        color={colors.ink}
        style={styles.rowValue}
        numberOfLines={2}
      >
        {value}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.paper,
  },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: layout.gutter,
    paddingVertical: space.sm,
  },
  back: {
    width: 30,
    height: 30,
    borderRadius: radius.pill,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
  },
  backPlaceholder: {
    width: 30,
  },
  content: {
    paddingHorizontal: layout.gutter,
    paddingBottom: space['4xl'],
  },
  inner: {
    width: '100%',
    maxWidth: layout.maxWidth,
    alignSelf: 'center',
    gap: space.lg,
  },
  head: {
    gap: space.xs,
    paddingTop: space.sm,
  },
  section: {
    gap: space.md,
  },
  sectionHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  serviceRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.sm,
  },
  serviceText: {
    flex: 1,
    gap: 2,
  },
  actions: {
    flexDirection: 'row',
    gap: space.sm,
    flexWrap: 'wrap',
  },
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: space.lg,
    paddingVertical: 3,
  },
  rowValue: {
    flex: 1,
    textAlign: 'right',
    fontWeight: '600',
  },
  checksHead: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
    gap: space.md,
    marginTop: space.sm,
  },
  list: {
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.lg,
    backgroundColor: colors.surface,
    paddingHorizontal: space.lg,
  },
  item: {
    paddingVertical: 2,
  },
  itemBorder: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
  },
});
