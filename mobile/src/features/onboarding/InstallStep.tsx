import { Ionicons } from '@expo/vector-icons';
import { useEffect, useRef, useState } from 'react';
import { Alert, AppState, StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { LogView } from '../../components/LogView';
import { ProgressBar } from '../../components/ProgressBar';
import { StatusDot } from '../../components/StatusDot';
import { Text } from '../../components/Text';
import { formatBytes, formatPercent } from '../../lib/format';
import { packById } from '../../lib/packs';
import { Installer } from '../../services/installer';
import { colors, radius, space } from '../../theme/tokens';
import type {
  ButlerConfig,
  InstallSnapshot,
  PackId,
  ServiceRuntime,
} from '../../types';

interface Props {
  packId: PackId;
  manifestBaseUrl: string;
  config: ButlerConfig;
  token?: string;
  initial: InstallSnapshot | null;
  onSnapshot: (snapshot: InstallSnapshot) => void;
  onService: (service: ServiceRuntime) => void;
  onToken: (token?: string) => void;
  onNext: () => void;
  onCancel: () => void;
}

const phaseLabel: Record<InstallSnapshot['phase'], string> = {
  idle: '准备中',
  preparing: '读取资源清单',
  downloading: '正在下载',
  paused: '已暂停',
  verifying: '校验文件',
  extracting: '解压内核',
  starting: '启动内核',
  done: '安装完成',
  failed: '安装失败',
  cancelled: '已取消',
};

const itemLabel: Record<string, string> = {
  pending: '等待',
  downloading: '下载中',
  paused: '已暂停',
  verifying: '校验',
  done: '完成',
  failed: '失败',
};

export function InstallStep({
  packId,
  manifestBaseUrl,
  config,
  token,
  initial,
  onSnapshot,
  onService,
  onToken,
  onNext,
  onCancel,
}: Props) {
  const [snapshot, setSnapshot] = useState<InstallSnapshot | null>(initial);
  const installerRef = useRef<Installer | null>(null);
  const startedRef = useRef(false);
  const persistTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latestRef = useRef<InstallSnapshot | null>(initial);

  const persist = (next: InstallSnapshot, immediate = false) => {
    latestRef.current = next;
    setSnapshot(next);
    if (immediate) {
      if (persistTimer.current) {
        clearTimeout(persistTimer.current);
        persistTimer.current = null;
      }
      onSnapshot(next);
      return;
    }
    if (!persistTimer.current) {
      persistTimer.current = setTimeout(() => {
        persistTimer.current = null;
        if (latestRef.current) onSnapshot(latestRef.current);
      }, 900);
    }
  };

  const start = (resumeFrom: InstallSnapshot | null) => {
    if (installerRef.current) return;
    const installer = new Installer({
      packId,
      manifestBaseUrl,
      config,
      token,
      initial: resumeFrom,
      hooks: {
        onUpdate: (next) => {
          const phaseChanged = latestRef.current?.phase !== next.phase;
          persist(next, phaseChanged || next.phase === 'done' || next.phase === 'failed');
        },
        onService,
        onToken,
      },
    });
    installerRef.current = installer;
    void installer.run().finally(() => {
      installerRef.current = null;
    });
  };

  useEffect(() => {
    const subscription = AppState.addEventListener('change', (state) => {
      if (state !== 'active') void installerRef.current?.pause();
    });
    return () => subscription.remove();
  }, []);

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    const resumable =
      !initial ||
      ['preparing', 'downloading', 'verifying', 'extracting', 'starting'].includes(initial.phase);
    if (resumable) {
      start(initial);
    }
    return () => {
      if (persistTimer.current) clearTimeout(persistTimer.current);
      void installerRef.current?.pause();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const phase = snapshot?.phase ?? 'preparing';
  const total = snapshot?.totalBytes ?? 0;
  const completed = snapshot?.completedBytes ?? 0;
  const progress = total > 0 ? completed / total : 0;
  const pack = packById(packId);
  const isActive = ['preparing', 'downloading', 'verifying', 'extracting', 'starting'].includes(
    phase,
  );

  const pause = async () => {
    await installerRef.current?.pause();
  };

  const resume = () => {
    if (snapshot) start(snapshot);
  };

  const cancel = () => {
    Alert.alert('取消安装？', '已下载的临时文件会被删除，资源包需要重新下载。', [
      { text: '继续安装', style: 'cancel' },
      {
        text: '取消安装',
        style: 'destructive',
        onPress: () => {
          void (async () => {
            await installerRef.current?.cancel();
            onCancel();
          })();
        },
      },
    ]);
  };

  const failedItems = snapshot?.items.filter((item) => item.status === 'failed') ?? [];

  return (
    <>
      <View style={styles.head}>
        <View style={styles.headRow}>
          <View style={styles.headText}>
            <Text variant="display">{phase === 'done' ? '装好了' : '正在把管家放进手机'}</Text>
            <Text variant="small" color={colors.muted}>
              {pack.name}包 · {pack.sizeLabel}
            </Text>
          </View>
          <Badge
            label={phaseLabel[phase]}
            tone={
              phase === 'done'
                ? 'success'
                : phase === 'failed'
                  ? 'danger'
                  : phase === 'paused'
                    ? 'warn'
                    : 'accent'
            }
          />
        </View>
      </View>

      <Card style={styles.progressCard}>
        <View style={styles.progressTop}>
          <Text variant="monoLarge">{formatPercent(progress)}</Text>
          <View style={styles.progressMeta}>
            <Text variant="monoSmall" color={colors.muted}>
              {formatBytes(completed)} / {formatBytes(total)}
            </Text>
            <Text variant="micro" color={colors.muted}>
              {snapshot?.items.length ?? 0} 个文件 · 资源清单 {snapshot?.manifestVersion ?? '待读取'}
            </Text>
          </View>
        </View>
        <ProgressBar value={progress} height={10} />
        <View style={styles.progressFoot}>
          <StatusDot
            tone={phase === 'done' ? 'success' : phase === 'failed' ? 'danger' : 'accent'}
          />
          <Text variant="micro" color={colors.muted}>
            {phase === 'paused'
              ? '已暂停，继续时从断点续传。'
              : phase === 'done'
                ? `内核地址 ${snapshot?.coreUrl ?? '127.0.0.1:8787'}`
                : phase === 'failed'
                  ? snapshot?.error ?? '安装失败'
                  : '下载期间请保持应用在前台。'}
          </Text>
        </View>
      </Card>

      {snapshot && snapshot.items.length > 0 ? (
        <View style={styles.items}>
          {snapshot.items.map((item, index) => {
            const itemPercent =
              item.file.bytes > 0
                ? Math.max(0, Math.min(1, item.receivedBytes / item.file.bytes))
                : 0;
            return (
              <View key={item.file.id} style={[styles.item, index > 0 && styles.itemBorder]}>
                <View style={styles.itemTop}>
                  <View style={styles.itemName}>
                    <Text variant="small" style={styles.itemTitle} numberOfLines={1}>
                      {item.file.name}
                    </Text>
                    <Text variant="micro" color={colors.muted} numberOfLines={1}>
                      {item.file.path} · {formatBytes(item.file.bytes)}
                    </Text>
                  </View>
                  <Text
                    variant="micro"
                    color={
                      item.status === 'failed'
                        ? colors.danger
                        : item.status === 'done'
                          ? colors.success
                          : colors.muted
                    }
                    style={styles.itemStatus}
                  >
                    {itemLabel[item.status] ?? item.status}
                  </Text>
                </View>
                <ProgressBar
                  value={itemPercent}
                  height={4}
                  tone={
                    item.status === 'failed'
                      ? 'danger'
                      : item.status === 'done'
                        ? 'success'
                        : 'accent'
                  }
                />
                {item.status === 'downloading' ? (
                  <Text variant="monoSmall" color={colors.faint} style={styles.itemBytes}>
                    {formatBytes(item.receivedBytes)} / {formatBytes(item.file.bytes)}
                  </Text>
                ) : null}
              </View>
            );
          })}
        </View>
      ) : null}

      <View style={styles.logHead}>
        <Text variant="small" color={colors.inkSoft} style={styles.logTitle}>
          安装日志
        </Text>
        <Text variant="micro" color={colors.faint}>
          最近 {snapshot?.logs.length ?? 0} 条
        </Text>
      </View>
      <LogView logs={snapshot?.logs ?? []} height={190} />

      {failedItems.length > 0 ? (
        <Card tone="alt" style={styles.errorCard}>
          <Text variant="small" color={colors.danger}>
            {failedItems.length} 个文件失败：{failedItems[0].error}
          </Text>
        </Card>
      ) : null}

      {phase === 'done' ? (
        <Card tone="accent" style={styles.doneCard}>
          <View style={styles.doneRow}>
            <Ionicons name="checkmark-circle" size={20} color={colors.success} />
            <View style={styles.doneText}>
              <Text variant="bodyStrong">本机内核已启动</Text>
              <Text variant="micro" color={colors.inkSoft}>
                {snapshot?.coreUrl ?? 'http://127.0.0.1:8787'} · 已通过 /healthz
              </Text>
            </View>
          </View>
        </Card>
      ) : null}

      <View style={styles.footerBlock}>
        {isActive ? (
          <>
            <Button label="暂停下载" variant="secondary" onPress={() => void pause()} fullWidth />
            <Button label="取消安装" variant="ghost" onPress={cancel} fullWidth />
          </>
        ) : phase === 'paused' ? (
          <>
            <Button label="继续安装" onPress={resume} fullWidth />
            <Button label="取消安装" variant="ghost" onPress={cancel} fullWidth />
          </>
        ) : phase === 'failed' ? (
          <>
            <Button label="重试" onPress={resume} fullWidth />
            <Button label="取消安装" variant="ghost" onPress={cancel} fullWidth />
          </>
        ) : phase === 'done' ? (
          <Button label="继续必要配置" onPress={onNext} fullWidth />
        ) : (
          <Button label="重新开始" onPress={() => start(null)} fullWidth />
        )}
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  head: {
    gap: space.md,
    paddingTop: space.md,
  },
  headRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: space.md,
  },
  headText: {
    flex: 1,
    gap: space.xs,
  },
  progressCard: {
    gap: space.md,
  },
  progressTop: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
    gap: space.md,
  },
  progressMeta: {
    alignItems: 'flex-end',
    gap: 2,
  },
  progressFoot: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
  },
  items: {
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.lg,
    backgroundColor: colors.surface,
    paddingHorizontal: space.lg,
  },
  item: {
    paddingVertical: space.md,
    gap: 6,
  },
  itemBorder: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
  },
  itemTop: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: space.md,
  },
  itemName: {
    flex: 1,
    gap: 1,
  },
  itemTitle: {
    fontWeight: '600',
  },
  itemStatus: {
    fontWeight: '600',
  },
  itemBytes: {
    marginTop: 1,
  },
  logHead: {
    flexDirection: 'row',
    alignItems: 'baseline',
    justifyContent: 'space-between',
  },
  logTitle: {
    fontWeight: '600',
  },
  errorCard: {
    borderColor: colors.dangerSoft,
  },
  doneCard: {
    gap: space.sm,
  },
  doneRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.sm,
  },
  doneText: {
    flex: 1,
    gap: 2,
  },
  footerBlock: {
    gap: space.sm,
    paddingTop: space.sm,
  },
});
