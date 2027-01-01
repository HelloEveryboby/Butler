import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { Card } from '../components/Card';
import { Notice } from '../components/Notice';
import { ProgressBar } from '../components/ProgressBar';
import { Screen } from '../components/Screen';
import { Text } from '../components/Text';
import { formatBytes } from '../lib/format';
import {
  describeRuntimes,
  fetchRuntimeManifest,
  installRuntime,
  readRuntimeIndex,
  removeRuntime,
  runtimeAbi,
  runtimeSourceUrl,
  type RuntimeManifest,
  type RuntimeState,
} from '../services/runtimes';
import { useApp } from '../state/AppProvider';
import { workspaceRoot } from '../services/downloader';
import { colors, layout, radius, space } from '../theme/tokens';

const STATUS_LABEL = {
  embedded: '已内置',
  installed: '已安装',
  available: '可下载',
  'no-build': '无适配包',
  unsupported: '平台不支持',
} as const;

const STATUS_TONE = {
  embedded: 'success',
  installed: 'success',
  available: 'accent',
  'no-build': 'warn',
  unsupported: 'neutral',
} as const;

export default function RuntimesScreen() {
  const router = useRouter();
  const { config } = useApp();
  const workspace = config.workspaceDir || workspaceRoot();
  const [manifest, setManifest] = useState<RuntimeManifest | null>(null);
  const [states, setStates] = useState<RuntimeState[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [next, index] = await Promise.all([fetchRuntimeManifest(), readRuntimeIndex(workspace)]);
      setManifest(next);
      setStates(describeRuntimes(next, index));
    } catch (loadError) {
      setManifest(null);
      setStates([]);
      setError(loadError instanceof Error ? loadError.message : '读取运行时清单失败');
    } finally {
      setLoading(false);
    }
  }, [workspace]);

  useEffect(() => {
    void load();
  }, [load]);

  const install = async (state: RuntimeState) => {
    setBusyId(state.entry.id);
    setProgress(0);
    setError(null);
    try {
      await installRuntime(state.entry, workspace, (value) => {
        setProgress(value.totalBytes > 0 ? value.receivedBytes / value.totalBytes : 0);
      });
      await load();
    } catch (installError) {
      setError(installError instanceof Error ? installError.message : '安装失败');
    } finally {
      setBusyId(null);
      setProgress(0);
    }
  };

  const confirmRemove = (state: RuntimeState) => {
    Alert.alert(`删除 ${state.entry.name}？`, '只删除这台手机上的运行时文件，不影响内核和其它数据。', [
      { text: '取消', style: 'cancel' },
      {
        text: '删除',
        style: 'destructive',
        onPress: () => {
          void (async () => {
            try {
              await removeRuntime(workspace, state.entry.id);
              await load();
            } catch (removeError) {
              setError(removeError instanceof Error ? removeError.message : '删除失败');
            }
          })();
        },
      },
    ]);
  };

  return (
    <Screen edges={['top']}>
      <View style={styles.header}>
        <Pressable
          onPress={() => router.back()}
          accessibilityRole="button"
          accessibilityLabel="返回"
          style={({ pressed }) => [styles.back, { opacity: pressed ? 0.6 : 1 }]}
        >
          <Ionicons name="chevron-back" size={18} color={colors.ink} />
        </Pressable>
        <View style={styles.headerText}>
          <Text variant="label" color={colors.muted}>
            BUTLER · 运行时
          </Text>
          <Text variant="heading">运行环境</Text>
        </View>
        <Badge label={runtimeAbi()} tone="neutral" mono />
      </View>

      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.inner}>
          {!runtimeSourceUrl() ? (
            <Notice tone="warn">
              还没有配置运行时源。设置 EXPO_PUBLIC_RUNTIME_BASE_URL 指向放 runtimes.json 的地址后，
              这里会列出可下载的环境。
            </Notice>
          ) : null}

          {error ? (
            <Notice tone="danger" action={<Button label="重试" size="sm" variant="secondary" onPress={() => void load()} />}>
              {error}
            </Notice>
          ) : null}

          {loading ? (
            <Card>
              <Text variant="small" color={colors.muted}>
                正在读取清单…
              </Text>
            </Card>
          ) : null}

          {!loading && !states.length && !error ? (
            <Card tone="alt" style={styles.empty}>
              <Text variant="subheading">清单里还没有运行时</Text>
              <Text variant="small" color={colors.muted}>
                在运行时源里放一份 runtimes.json，声明 Node、Python、C/C++ 工具链等即可出现在这里。
              </Text>
            </Card>
          ) : null}

          {states.map((state) => {
            const size = state.installed?.bytes ?? state.target?.bytes;
            const installing = busyId === state.entry.id;
            return (
              <Card key={state.entry.id} style={styles.item}>
                <View style={styles.itemHead}>
                  <View style={styles.itemTitle}>
                    <Text variant="bodyStrong">{state.entry.name}</Text>
                    <Text variant="micro" color={colors.muted}>
                      {state.entry.version ? `${state.entry.version} · ` : ''}
                      {state.entry.kind === 'interpreter'
                        ? '语言运行时'
                        : state.entry.kind === 'toolchain'
                          ? '编译工具链'
                          : '脚本引擎'}
                      {size ? ` · ${formatBytes(size)}` : ''}
                    </Text>
                  </View>
                  <Badge label={STATUS_LABEL[state.status]} tone={STATUS_TONE[state.status]} />
                </View>

                {state.entry.note ? (
                  <Text variant="micro" color={colors.muted}>
                    {state.entry.note}
                  </Text>
                ) : null}
                {state.reason ? (
                  <Text variant="micro" color={colors.faint}>
                    {state.reason}
                  </Text>
                ) : null}

                {installing ? (
                  <View style={styles.progress}>
                    <ProgressBar value={progress} />
                    <Text variant="micro" color={colors.muted}>
                      下载中 {Math.round(progress * 100)}%
                    </Text>
                  </View>
                ) : null}

                <View style={styles.itemActions}>
                  {state.status === 'available' ? (
                    <Button
                      label={`下载并安装${state.entry.required ? '（必需）' : ''}`}
                      size="sm"
                      onPress={() => void install(state)}
                      disabled={Boolean(busyId)}
                    />
                  ) : null}
                  {state.status === 'installed' ? (
                    <Button
                      label="删除"
                      size="sm"
                      variant="secondary"
                      onPress={() => confirmRemove(state)}
                      disabled={Boolean(busyId)}
                    />
                  ) : null}
                  {state.status === 'embedded' ? (
                    <Text variant="micro" color={colors.success}>
                      随应用分发，不需要下载。
                    </Text>
                  ) : null}
                </View>
              </Card>
            );
          })}

          <Card tone="alt" style={styles.note}>
            <Text variant="small" color={colors.inkSoft}>
              Android 10 起系统禁止应用执行自身数据目录里的二进制文件。下载、校验、解压、登记都会真实完成，
              但 Node、C/C++ 这类需要启动独立进程的运行时，要真正跑起来还得在打包时内置，
              或者改用嵌入式 JS 引擎。Python 由应用内置的 Chaquopy 提供，不受这条限制。
            </Text>
          </Card>
        </View>
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
    paddingHorizontal: layout.gutter,
    paddingTop: space.lg,
    paddingBottom: space.md,
  },
  back: {
    width: 34,
    height: 34,
    borderRadius: radius.md,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.line,
  },
  headerText: {
    flex: 1,
    gap: 2,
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
  empty: {
    gap: space.sm,
  },
  item: {
    gap: space.md,
  },
  itemHead: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.md,
  },
  itemTitle: {
    flex: 1,
    gap: 2,
  },
  progress: {
    gap: space.xs,
  },
  itemActions: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
  },
  note: {
    borderStyle: 'dashed',
  },
});
