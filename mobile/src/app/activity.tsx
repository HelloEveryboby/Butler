import { useCallback, useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { Badge } from '../components/Badge';
import { Card } from '../components/Card';
import { Notice } from '../components/Notice';
import { SubPage } from '../components/SubPage';
import { Text } from '../components/Text';
import { getActivity, type ActivityItem, type ActivityPayload } from '../services/coreClient';
import { useApp } from '../state/AppProvider';
import { colors, space } from '../theme/tokens';

const KIND_LABEL: Record<string, string> = {
  run: '定时任务',
  chat: '对话',
  approval: '确认',
  edit: '改动',
};

function toneOf(item: ActivityItem): 'success' | 'danger' | 'warn' | 'neutral' {
  if (item.status === 'done' || item.status === 'approved') return 'success';
  if (item.status === 'failed' || item.status === 'denied' || item.status === 'error') return 'danger';
  if (item.status === 'running' || item.status === 'pending') return 'warn';
  return 'neutral';
}

export default function ActivityScreen() {
  const { service } = useApp();
  const [data, setData] = useState<ActivityPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!service.running) return;
    try {
      setError(null);
      setData(await getActivity());
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取活动失败');
    }
  }, [service.running]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <SubPage title="活动" subtitle="内核记录的每一次执行、确认与文件改动。">
      {!service.running ? (
        <Notice tone="warn">内核离线，活动记录读不到。启动内核后回到这里。</Notice>
      ) : null}

      {error ? <Notice tone="danger">{error}</Notice> : null}

      {service.running && data?.empty ? (
        <Notice>还没有活动记录。跑一次对话或一个定时任务后，这里会出现。</Notice>
      ) : null}

      {data?.items.length ? (
        <Card style={styles.card}>
          {data.items.map((item, index) => (
            <View
              key={`${item.kind}-${item.ref ?? index}`}
              style={[styles.row, index > 0 && styles.divider]}
            >
              <View style={styles.rowHead}>
                <Text variant="subheading" style={styles.flex} numberOfLines={2}>
                  {item.title}
                </Text>
                <Badge label={KIND_LABEL[item.kind] ?? item.kind} tone={toneOf(item)} />
              </View>
              {item.detail ? (
                <Text variant="small" color={colors.inkSoft} numberOfLines={3}>
                  {item.detail}
                </Text>
              ) : null}
              <Text variant="micro" color={colors.muted}>
                {item.at_local ?? ''}
                {item.status ? ` · ${item.status}` : ''}
              </Text>
            </View>
          ))}
        </Card>
      ) : null}

      {data?.turns.length ? (
        <>
          <Text variant="label" color={colors.muted} style={styles.section}>
            检查点 · 最近 {data.turn_count} 轮文件改动
          </Text>
          <Card style={styles.card}>
            {data.turns.map((turn, index) => (
              <View key={turn.ref ?? index} style={[styles.row, index > 0 && styles.divider]}>
                <Text variant="small">{turn.title}</Text>
                {turn.detail ? (
                  <Text variant="micro" color={colors.muted} numberOfLines={2}>
                    {turn.detail}
                  </Text>
                ) : null}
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
  row: {
    gap: space.xs,
    paddingVertical: space.md,
  },
  divider: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
  },
  rowHead: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.sm,
  },
  flex: {
    flex: 1,
  },
  section: {
    marginTop: space.xl,
  },
});
