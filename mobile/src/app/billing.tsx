import { useCallback, useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { Card } from '../components/Card';
import { Notice } from '../components/Notice';
import { SubPage } from '../components/SubPage';
import { Text } from '../components/Text';
import { getBilling, type BillingPayload, type MoneyBucket, type PeriodStats } from '../services/coreClient';
import { useApp } from '../state/AppProvider';
import { colors, space } from '../theme/tokens';

function money(buckets: MoneyBucket[] | undefined): string {
  if (!buckets?.length) return '—';
  return buckets.map((bucket) => `${bucket.total.toFixed(2)} ${bucket.currency}`).join(' · ');
}

function Stat({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <View style={styles.stat}>
      <Text variant="micro" color={colors.muted}>
        {label}
      </Text>
      <Text variant="subheading">{value}</Text>
      {detail ? (
        <Text variant="micro" color={colors.muted}>
          {detail}
        </Text>
      ) : null}
    </View>
  );
}

function periodDetail(period: PeriodStats | undefined): string {
  if (!period) return '';
  return `${period.calls} 次 · ${period.tokens} tokens`;
}

export default function BillingScreen() {
  const { service } = useApp();
  const [data, setData] = useState<BillingPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!service.running) return;
    try {
      setError(null);
      setData(await getBilling());
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取账单失败');
    }
  }, [service.running]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <SubPage title="花费" subtitle="内核逐次记录的 token 与金额。">
      {!service.running ? <Notice tone="warn">内核离线，账单读不到。</Notice> : null}
      {error ? <Notice tone="danger">{error}</Notice> : null}
      {data?.hint ? <Notice>{data.hint}</Notice> : null}

      <Card style={styles.card}>
        <View style={styles.stats}>
          <Stat label="今天" value={money(data?.today?.cost)} detail={periodDetail(data?.today)} />
          <Stat label="本月" value={money(data?.month?.cost)} detail={periodDetail(data?.month)} />
        </View>
      </Card>

      {data?.by_model?.length ? (
        <>
          <Text variant="label" color={colors.muted} style={styles.section}>
            按模型
          </Text>
          <Card>
            {data.by_model.map((row, index) => (
              <View key={row.model ?? index} style={[styles.row, index > 0 && styles.divider]}>
                <Text variant="small" style={styles.flex} numberOfLines={1}>
                  {row.model ?? '未标注'}
                </Text>
                <Text variant="micro" color={colors.muted}>
                  {row.calls ?? 0} 次 · {money(row.cost)}
                </Text>
              </View>
            ))}
          </Card>
        </>
      ) : null}

      {data?.by_task?.length ? (
        <>
          <Text variant="label" color={colors.muted} style={styles.section}>
            按任务
          </Text>
          <Card>
            {data.by_task.map((row, index) => (
              <View key={row.task ?? index} style={[styles.row, index > 0 && styles.divider]}>
                <Text variant="small" style={styles.flex} numberOfLines={1}>
                  {row.task ?? '未命名'}
                </Text>
                <Text variant="micro" color={colors.muted}>
                  {row.calls ?? 0} 次 · {money(row.cost)}
                </Text>
              </View>
            ))}
          </Card>
        </>
      ) : null}

      {data?.budget?.model ? (
        <Text variant="micro" color={colors.muted} style={styles.budget}>
          预算模型 {data.budget.model}
          {data.budget.max_cost ? ` · 单次上限 ${data.budget.max_cost}` : ''}
          {data.budget.max_tokens ? ` · token 上限 ${data.budget.max_tokens}` : ''}
        </Text>
      ) : null}
    </SubPage>
  );
}

const styles = StyleSheet.create({
  card: {
    marginTop: space.lg,
  },
  stats: {
    flexDirection: 'row',
    gap: space.lg,
  },
  stat: {
    flex: 1,
    gap: 2,
  },
  section: {
    marginTop: space.xl,
    marginBottom: space.sm,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
    paddingVertical: space.md,
  },
  divider: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
  },
  flex: {
    flex: 1,
  },
  budget: {
    marginTop: space.lg,
  },
});
