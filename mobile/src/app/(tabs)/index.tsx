import { useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState, type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { Notice } from '../../components/Notice';
import { SkeletonLines } from '../../components/Skeleton';
import { Text } from '../../components/Text';
import { PageScaffold } from '../../features/main/PageScaffold';
import { formatDateLong } from '../../lib/format';
import {
  getToday,
  respondApproval,
  type MoneyRow,
  type TodayItem,
  type TodayPayload,
} from '../../services/coreClient';
import {
  describeRuntimes,
  fetchRuntimeManifest,
  missingRequired,
  readRuntimeIndex,
  runtimeSourceUrl,
} from '../../services/runtimes';
import { useApp } from '../../state/AppProvider';
import { colors, space } from '../../theme/tokens';

const STATUS_LABEL: Record<string, string> = {
  done: '完成',
  failed: '失败',
  timeout: '超时',
  stopped: '已停止',
  running: '进行中',
  deferred: '排队',
  needs_confirmation: '待确认',
};

const STATUS_TONE = {
  done: 'success',
  failed: 'danger',
  timeout: 'danger',
  stopped: 'neutral',
  running: 'info',
  deferred: 'warn',
  needs_confirmation: 'warn',
} as const;

function toneFor(status?: string) {
  return STATUS_TONE[status as keyof typeof STATUS_TONE] ?? 'neutral';
}

function moneyText(rows: MoneyRow[]): string {
  if (!rows.length) return '—';
  return rows.map((row) => `${row.currency} ${row.total.toFixed(2)}`).join(' · ');
}

export default function TodayScreen() {
  const router = useRouter();
  const { service, config, refreshService } = useApp();
  const [data, setData] = useState<TodayPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [opinionBusyId, setOpinionBusyId] = useState<string | null>(null);
  const [missingRuntimes, setMissingRuntimes] = useState<string[]>([]);

  const checkRuntimes = useCallback(async () => {
    if (!runtimeSourceUrl()) {
      setMissingRuntimes([]);
      return;
    }
    try {
      const workspace = config.workspaceDir || '';
      const [manifest, index] = await Promise.all([
        fetchRuntimeManifest(),
        workspace ? readRuntimeIndex(workspace) : Promise.resolve([]),
      ]);
      setMissingRuntimes(missingRequired(describeRuntimes(manifest, index)).map((s) => s.entry.name));
    } catch {
      setMissingRuntimes([]);
    }
  }, [config.workspaceDir]);

  const load = useCallback(async () => {
    try {
      setError(null);
      const payload = await getToday();
      setData(payload);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : '读取今日状态失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      void (async () => {
        await refreshService();
        await load();
        await checkRuntimes();
      })();
    }, [checkRuntimes, load, refreshService]),
  );

  const refresh = async () => {
    setRefreshing(true);
    await refreshService();
    await load();
    setRefreshing(false);
  };

  const decide = async (id: string, approved: boolean) => {
    setOpinionBusyId(id);
    try {
      await respondApproval(id, approved);
      await load();
    } catch (decideError) {
      setError(decideError instanceof Error ? decideError.message : '确认没有送达');
    } finally {
      setOpinionBusyId(null);
    }
  };

  const counts = data?.counts;
  const subtitle = data ? `${data.weekday} · ${data.date}` : formatDateLong();

  return (
    <PageScaffold
      kicker="BUTLER · 今日"
      title="今天"
      subtitle={subtitle}
      refreshing={refreshing}
      onRefresh={() => void refresh()}
    >
      {!service.running ? (
        <Notice
          tone="warn"
          action={
            <Button
              label="去启动环境"
              size="sm"
              variant="secondary"
              onPress={() => router.push('/environment')}
            />
          }
        >
          内核离线，今日状态读不到。先让水灌满鱼缸，再回来看。
        </Notice>
      ) : null}

      {error ? (
        <Notice
          tone="danger"
          action={<Button label="重试" size="sm" variant="secondary" onPress={() => void load()} />}
        >
          {error}
        </Notice>
      ) : null}

      {missingRuntimes.length ? (
        <Notice
          tone="warn"
          action={
            <Button
              label="去下载"
              size="sm"
              variant="secondary"
              onPress={() => router.push('/runtimes')}
            />
          }
        >
          还缺运行时：{missingRuntimes.join('、')}。装好之后，Butler 才能调用依赖它们的脚本和工具。
        </Notice>
      ) : null}

      <Card style={styles.overview}>
        <View style={styles.stats}>
          {[
            { label: '等你确认', value: counts?.waiting ?? 0, tone: 'warn' as const },
            { label: '正在做', value: counts?.active ?? 0, tone: 'info' as const },
            { label: '今天完成', value: counts?.done ?? 0, tone: 'success' as const },
            { label: '失败', value: counts?.failed ?? 0, tone: 'danger' as const },
          ].map((stat) => (
            <View key={stat.label} style={styles.stat}>
              <Text variant="number" color={colors.ink} style={styles.statValue}>
                {stat.value}
              </Text>
              <Text variant="micro" color={colors.muted}>
                {stat.label}
              </Text>
            </View>
          ))}
        </View>
        <View style={styles.costRow}>
          <View style={styles.costItem}>
            <Text variant="micro" color={colors.muted}>
              今日花费
            </Text>
            <Text variant="monoSmall" color={colors.inkSoft}>
              {moneyText(data?.cost.today ?? [])}
            </Text>
          </View>
          <View style={styles.costItem}>
            <Text variant="micro" color={colors.muted}>
              调用
            </Text>
            <Text variant="monoSmall" color={colors.inkSoft}>
              {data?.cost.calls ?? 0} 次 · {data?.cost.tokens ?? 0} tokens
            </Text>
          </View>
          <View style={styles.costItem}>
            <Text variant="micro" color={colors.muted}>
              本月
            </Text>
            <Text variant="monoSmall" color={colors.inkSoft}>
              {moneyText(data?.cost.month ?? [])}
            </Text>
          </View>
        </View>
      </Card>

      {loading && !data ? (
        <Card>
          <SkeletonLines count={3} />
        </Card>
      ) : null}

      {data && data.schedule_error ? (
        <Notice tone="warn">定时任务读取有异常：{data.schedule_error}</Notice>
      ) : null}

      {data?.waiting.length ? (
        <Section title="等你确认" hint="会改动文件、执行命令或花钱的动作都停在这里。">
          {data.waiting.map((item) => (
            <WaitingRow
              key={`${item.kind}-${item.ref ?? item.title}`}
              item={item}
              busy={opinionBusyId === item.ref}
              onDecide={decide}
            />
          ))}
        </Section>
      ) : null}

      {data?.active.length ? (
        <Section title="正在做" hint="关掉页面也会继续，回来还能看到进度。">
          {data.active.map((item) => (
            <LogRow key={`${item.kind}-${item.ref ?? item.title}`} item={item} />
          ))}
        </Section>
      ) : null}

      {data?.done.length ? (
        <Section title="今天的结果" hint="失败和中途停止也会留在这里，不会消失。">
          {data.done.map((item) => (
            <LogRow key={`${item.kind}-${item.ref ?? item.title}`} item={item} />
          ))}
        </Section>
      ) : null}

      {data?.next.length ? (
        <Section title="接下来" hint="定时任务的下一次运行。">
          {data.next.map((task) => (
            <View key={task.task_id} style={styles.nextRow}>
              <Text variant="small" color={colors.ink} style={styles.rowTitle}>
                {task.name}
              </Text>
              <Text variant="micro" color={colors.muted}>
                {task.at_local ?? ''}
                {task.plan ? ` · ${task.plan}` : ''}
              </Text>
            </View>
          ))}
        </Section>
      ) : null}

      {data?.empty && service.running ? (
        <Card tone="alt" style={styles.empty}>
          <Text variant="subheading">今天还什么都没有</Text>
          <Text variant="small" color={colors.muted}>
            没有待确认，也没有正在跑的作业。去对话里说一件要做的事，结果会回到这里。
          </Text>
          <Button
            label="开始对话"
            size="sm"
            onPress={() => router.push('/chat')}
            fullWidth
          />
        </Card>
      ) : null}
    </PageScaffold>
  );
}

function Section({
  title,
  hint,
  children,
}: {
  title: string;
  hint: string;
  children: ReactNode;
}) {
  return (
    <View style={styles.section}>
      <View style={styles.sectionHead}>
        <Text variant="heading">{title}</Text>
        <Text variant="micro" color={colors.muted}>
          {hint}
        </Text>
      </View>
      <Card style={styles.sectionCard}>{children}</Card>
    </View>
  );
}

function WaitingRow({
  item,
  busy,
  onDecide,
}: {
  item: TodayItem;
  busy: boolean;
  onDecide: (id: string, approved: boolean) => void;
}) {
  const actionable = item.kind === 'approval' && Boolean(item.ref);
  return (
    <View style={styles.row}>
      <View style={styles.rowBody}>
        <Text variant="small" color={colors.ink} style={styles.rowTitle}>
          {item.title}
        </Text>
        {item.detail ? (
          <Text variant="micro" color={colors.muted} numberOfLines={2}>
            {item.detail}
          </Text>
        ) : null}
      </View>
      {actionable ? (
        <View style={styles.rowActions}>
          <Button
            label="允许"
            size="sm"
            loading={busy}
            disabled={Boolean(busy)}
            onPress={() => onDecide(item.ref as string, true)}
          />
          <Button
            label="拒绝"
            size="sm"
            variant="secondary"
            disabled={Boolean(busy)}
            onPress={() => onDecide(item.ref as string, false)}
          />
        </View>
      ) : (
        <Badge label={STATUS_LABEL[item.status ?? ''] ?? '待确认'} tone="warn" />
      )}
    </View>
  );
}

function LogRow({ item }: { item: TodayItem }) {
  return (
    <View style={styles.row}>
      <View style={styles.rowBody}>
        <Text variant="small" color={colors.ink} style={styles.rowTitle} numberOfLines={2}>
          {item.title}
        </Text>
        <Text variant="micro" color={colors.muted} numberOfLines={2}>
          {item.at_local ?? ''}
          {item.detail ? ` · ${item.detail}` : ''}
        </Text>
      </View>
      <Badge
        label={STATUS_LABEL[item.status ?? ''] ?? item.status ?? '—'}
        tone={toneFor(item.status)}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  overview: {
    gap: space.lg,
  },
  stats: {
    flexDirection: 'row',
    gap: space.md,
  },
  stat: {
    flex: 1,
    gap: 2,
  },
  statValue: {
    fontSize: 26,
    lineHeight: 32,
  },
  costRow: {
    flexDirection: 'row',
    gap: space.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
    paddingTop: space.md,
  },
  costItem: {
    flex: 1,
    gap: 2,
  },
  section: {
    gap: space.sm,
  },
  sectionHead: {
    gap: 2,
  },
  sectionCard: {
    gap: space.md,
    paddingVertical: space.md,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
  },
  rowBody: {
    flex: 1,
    gap: 2,
  },
  rowTitle: {
    fontWeight: '600',
  },
  rowActions: {
    flexDirection: 'row',
    gap: space.sm,
  },
  nextRow: {
    gap: 2,
    paddingVertical: 2,
  },
  empty: {
    gap: space.md,
  },
});
