import { useCallback, useEffect, useState } from 'react';
import { Alert, Pressable, StyleSheet, View } from 'react-native';
import { Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { Card } from '../components/Card';
import { Notice } from '../components/Notice';
import { SubPage } from '../components/SubPage';
import { Text } from '../components/Text';
import { TextField } from '../components/TextField';
import {
  applySoftware,
  listQuarantine,
  listSoftware,
  planSoftware,
  purgeQuarantine,
  restoreQuarantine,
  type QuarantineItem,
  type SoftwareItem,
  type SoftwarePlan,
} from '../services/coreClient';
import { useApp } from '../state/AppProvider';
import { colors, space } from '../theme/tokens';

function humanSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return '—';
  const mb = bytes / 1024 / 1024;
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb.toFixed(0)} MB`;
}

export default function SoftwareScreen() {
  const { service } = useApp();
  const [query, setQuery] = useState('');
  const [items, setItems] = useState<SoftwareItem[]>([]);
  const [selected, setSelected] = useState<{ name: string; plan: SoftwarePlan } | null>(null);
  const [quarantine, setQuarantine] = useState<QuarantineItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!service.running) return;
    try {
      setError(null);
      const [software, bin] = await Promise.all([listSoftware(query), listQuarantine()]);
      setItems(software.items);
      setQuarantine(bin.items);
      setError(software.error ?? bin.error ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取软件清单失败');
    }
  }, [service.running, query]);

  useEffect(() => {
    void load();
  }, [load]);

  const openPlan = async (name: string) => {
    setBusy(true);
    try {
      const { plan, error: planError } = await planSoftware(name);
      if (planError) setError(planError);
      else if (plan) setSelected({ name, plan });
    } catch (err) {
      setError(err instanceof Error ? err.message : '生成计划失败');
    } finally {
      setBusy(false);
    }
  };

  const runApply = (dryRun: boolean) => {
    if (!selected) return;
    const execute = async () => {
      setBusy(true);
      try {
        const { error: applyError } = await applySoftware({
          name: selected.name,
          files: selected.plan.files ?? [],
          registry: selected.plan.registry ?? [],
          dry_run: dryRun,
        });
        if (applyError) setError(applyError);
        else {
          setSelected(null);
          await load();
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : '执行失败');
      } finally {
        setBusy(false);
      }
    };

    if (dryRun) {
      void execute();
      return;
    }
    Alert.alert(
      `卸载 ${selected.name}？`,
      '会移走文件并在隔离区保留副本，可从这里还原。',
      [
        { text: '取消', style: 'cancel' },
        { text: '卸载', style: 'destructive', onPress: () => void execute() },
      ],
    );
  };

  return (
    <SubPage title="软件与隔离" subtitle="扫描本机软件、预演卸载，误删可在隔离区还原。">
      {!service.running ? <Notice tone="warn">内核离线，软件清单读不到。</Notice> : null}
      {error ? <Notice tone="danger">{error}</Notice> : null}

      <TextField
        placeholder="按名称筛选"
        value={query}
        onChangeText={setQuery}
        onSubmitEditing={() => void load()}
        returnKeyType="search"
        autoCapitalize="none"
      />

      {selected ? (
        <Card style={styles.plan}>
          <View style={styles.planHead}>
            <Text variant="subheading" style={styles.flex} numberOfLines={2}>
              {selected.name}
            </Text>
            <Badge label="计划" tone="warn" />
          </View>
          <Text variant="small" color={colors.inkSoft}>
            将处理 {selected.plan.files?.length ?? 0} 个文件
            {selected.plan.registry?.length ? `、${selected.plan.registry.length} 项注册表` : ''}
            {selected.plan.size ? `，约 ${humanSize(selected.plan.size)}` : ''}。
          </Text>
          {selected.plan.files?.slice(0, 5).map((file) => (
            <Text key={file} variant="monoSmall" color={colors.muted} numberOfLines={1}>
              {file}
            </Text>
          ))}
          <View style={styles.planActions}>
            <Button
              label="预演"
              size="sm"
              variant="ghost"
              loading={busy}
              onPress={() => runApply(true)}
            />
            <Button
              label="确认卸载"
              size="sm"
              variant="danger"
              loading={busy}
              onPress={() => runApply(false)}
            />
            <Button label="取消" size="sm" variant="ghost" onPress={() => setSelected(null)} />
          </View>
        </Card>
      ) : null}

      {items.length ? (
        <Card style={styles.card}>
          {items.slice(0, 40).map((item, index) => (
            <Pressable
              key={item.name}
              accessibilityRole="button"
              disabled={busy}
              onPress={() => void openPlan(item.name)}
              style={({ pressed }) => [
                styles.row,
                index > 0 && styles.divider,
                pressed && styles.pressed,
              ]}
            >
              <Text variant="small" style={styles.flex} numberOfLines={1}>
                {item.name}
              </Text>
              <Text variant="micro" color={colors.muted}>
                {humanSize(item.size)}
              </Text>
            </Pressable>
          ))}
        </Card>
      ) : null}

      {service.running && !items.length ? (
        <Notice>没有扫描到软件。这个能力面向桌面系统，手机上通常为空。</Notice>
      ) : null}

      {quarantine.length ? (
        <>
          <Text variant="label" color={colors.muted} style={styles.section}>
            隔离区 · {quarantine.length} 项
          </Text>
          <Card>
            {quarantine.map((item, index) => (
              <View key={item.id} style={[styles.row, index > 0 && styles.divider]}>
                <Text variant="small" style={styles.flex} numberOfLines={1}>
                  {item.name ?? item.id}
                </Text>
                <Pressable
                  accessibilityRole="button"
                  hitSlop={8}
                  onPress={async () => {
                    const { error: restoreError } = await restoreQuarantine(item.id);
                    if (restoreError) setError(restoreError);
                    else await load();
                  }}
                >
                  <Text variant="small" color={colors.accentInk}>
                    还原
                  </Text>
                </Pressable>
                <Pressable
                  accessibilityRole="button"
                  hitSlop={8}
                  onPress={() =>
                    Alert.alert('彻底删除？', '删除后无法还原。', [
                      { text: '取消', style: 'cancel' },
                      {
                        text: '删除',
                        style: 'destructive',
                        onPress: async () => {
                          const { error: purgeError } = await purgeQuarantine(item.id);
                          if (purgeError) setError(purgeError);
                          else await load();
                        },
                      },
                    ])
                  }
                >
                  <Text variant="small" color={colors.danger}>
                    删除
                  </Text>
                </Pressable>
              </View>
            ))}
          </Card>
        </>
      ) : null}
    </SubPage>
  );
}

const styles = StyleSheet.create({
  card: {
    marginTop: space.md,
  },
  plan: {
    marginTop: space.md,
    gap: space.xs,
  },
  planHead: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.sm,
  },
  planActions: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    alignItems: 'center',
    gap: space.sm,
    marginTop: space.sm,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    paddingVertical: space.md,
    minHeight: 44,
  },
  divider: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
  },
  pressed: {
    opacity: 0.6,
  },
  flex: {
    flex: 1,
  },
  section: {
    marginTop: space.xl,
    marginBottom: space.sm,
  },
});
