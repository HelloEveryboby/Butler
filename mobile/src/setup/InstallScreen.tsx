import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import React, { useEffect, useState } from 'react';
import { Alert, StyleSheet, Text, View } from 'react-native';

import { Icon } from '../components/Icon';
import { AppBar, PageHeading, Screen, StepBar } from '../components/layout';
import { Badge, Button, Card, Placeholder, ProgressBar, SectionTitle } from '../components/ui';
import { getQueue } from '../services/setupApi';
import { useSetup } from '../state/SetupContext';
import { colors, font, radius, space } from '../theme/tokens';
import type { QueueItem } from '../types';
import type { SetupStackParamList } from '../navigation/types';
import { useInstallQueue } from './useInstallQueue';

type Props = NativeStackScreenProps<SetupStackParamList, 'Install'>;

export function InstallScreen({ navigation }: Props): React.JSX.Element {
  const { planId, queue, setPlan } = useSetup();
  const [localQueue, setLocalQueue] = useState<QueueItem[]>(queue);
  const { items, running, done, total, logs, toggle } = useInstallQueue(localQueue);

  useEffect(() => {
    if (localQueue.length > 0) return;
    void getQueue(planId).then((next) => {
      setLocalQueue(next);
      setPlan(planId, next);
    });
  }, [localQueue.length, planId, setPlan]);

  const active = items.find((item) => item.status === 'active');
  const doneCount = items.filter((item) => item.status === 'done').length;
  const pct = Math.round(total * 100);
  const installing = running && !done;

  const handleCancel = (): void => {
    Alert.alert('取消安装？', '已下载的部分会保留，下次可以继续。', [
      { text: '继续安装', style: 'cancel' },
      { text: '取消并返回', style: 'destructive', onPress: () => navigation.goBack() },
    ]);
  };

  return (
    <Screen
      header={
        <>
          <AppBar tag="安装" />
          <StepBar step={4} onBack={() => navigation.goBack()} />
        </>
      }
      footer={
        <>
          <Button
            label="继续配置"
            disabled={!done}
            onPress={() => navigation.navigate('Config')}
          />
          <Text style={styles.note}>
            {done ? '资源已就绪，接下来只差 3 项配置' : '安装完成后才能继续'}
          </Text>
        </>
      }
    >
      <PageHeading
        eyebrow="第 4 步 · 安装"
        title={done ? '资源已就绪' : installing ? '正在安装' : '已暂停'}
        sub={
          done
            ? '所有组件都已校验通过，可以进入配置。'
            : '按体积顺序安装，切换页面或锁屏都不会丢进度。'
        }
      />

      <Card style={styles.progressCard}>
        <View style={styles.progressTop}>
          <Text style={styles.pct}>
            {pct}
            <Text style={styles.pctUnit}>%</Text>
          </Text>
          <Badge
            label={done ? '完成' : running ? '下载中' : '已暂停'}
            tone={done ? 'ok' : running ? 'live' : 'warn'}
          />
        </View>
        <ProgressBar value={total} height={8} />
        <View style={styles.progressMeta}>
          <Text style={styles.progressMetaText} numberOfLines={1}>
            {done ? '全部完成' : active ? active.name : '等待中'}
          </Text>
          <Text style={styles.progressMetaText}>
            {done ? `${items.length} / ${items.length}` : `${doneCount} / ${items.length}`}
          </Text>
        </View>
      </Card>

      <SectionTitle title="安装队列" meta={`${doneCount}/${items.length}`} />
      <Card>
        {items.map((item, index) => {
          const paused = !running && item.status === 'active';
          return (
            <View
              key={item.id}
              style={[styles.item, index === items.length - 1 ? styles.itemLast : null]}
            >
              <View style={styles.itemHead}>
                <View style={styles.itemIcon}>
                  <Icon
                    name={item.status === 'done' ? 'check' : 'package'}
                    size={15}
                    color={item.status === 'done' ? colors.accent : colors.inkSoft}
                  />
                </View>
                <View style={styles.itemMain}>
                  <Text style={styles.itemName} numberOfLines={1}>
                    {item.name}
                  </Text>
                  <Text style={styles.itemMeta}>
                    {item.detail} · {item.size}
                  </Text>
                </View>
                {item.status === 'done' ? (
                  <Badge label="完成" tone="ok" />
                ) : paused ? (
                  <Badge label="暂停" tone="warn" />
                ) : item.status === 'active' ? (
                  <Badge label="安装中" tone="live" />
                ) : (
                  <Badge label="等待" tone="idle" />
                )}
              </View>
              {item.status !== 'wait' ? (
                <View style={styles.itemBar}>
                  <ProgressBar value={item.progress} height={4} />
                </View>
              ) : null}
            </View>
          );
        })}
      </Card>

      <View style={styles.actions}>
        <View style={styles.actionItem}>
          <Button
            label={running && !done ? '暂停' : '继续'}
            variant="secondary"
            icon={running && !done ? 'pause' : 'play'}
            onPress={toggle}
            disabled={done}
          />
        </View>
        <View style={styles.actionItem}>
          <Button label="取消" variant="secondary" icon="x" onPress={handleCancel} disabled={done} />
        </View>
      </View>

      <SectionTitle title="安装日志" meta={logs.length > 0 ? '最近 6 条' : ''} />
      <Card style={styles.logCard}>
        <Text style={styles.logText}>{logs.length > 0 ? logs.join('\n') : '等待开始…'}</Text>
      </Card>

      <Text style={styles.sectionTitle}>下一版</Text>
      <Placeholder title="断点续传与增量更新">
        v2 会把下载进度写入本地，杀掉 App 后仍能续装，并支持组件级增量更新。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  note: { textAlign: 'center', fontFamily: font.body, fontSize: 10.5, color: colors.muted },
  progressCard: { gap: 10 },
  progressTop: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between' },
  pct: {
    fontFamily: font.serif,
    fontSize: 34,
    fontWeight: '600',
    color: colors.ink,
    fontVariant: ['tabular-nums'],
  },
  pctUnit: { fontFamily: font.mono, fontSize: 12, color: colors.muted },
  progressMeta: { flexDirection: 'row', justifyContent: 'space-between' },
  progressMetaText: { fontFamily: font.body, fontSize: 11, color: colors.muted, maxWidth: '70%' },
  item: {
    paddingVertical: 10,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.line,
  },
  itemLast: { borderBottomWidth: 0 },
  itemHead: { flexDirection: 'row', alignItems: 'center', gap: 9 },
  itemIcon: {
    width: 28,
    height: 28,
    borderRadius: 8,
    backgroundColor: colors.paper3,
    alignItems: 'center',
    justifyContent: 'center',
  },
  itemMain: { flex: 1 },
  itemName: { fontFamily: font.body, fontSize: 12.5, color: colors.ink },
  itemMeta: { fontFamily: font.mono, fontSize: 10, color: colors.muted, marginTop: 2 },
  itemBar: { marginTop: 7, marginLeft: 37 },
  actions: { flexDirection: 'row', gap: 8, marginTop: space(4) },
  actionItem: { flex: 1 },
  logCard: { backgroundColor: colors.paper3, borderRadius: radius.sm },
  logText: { fontFamily: font.mono, fontSize: 10, lineHeight: 17.5, color: colors.muted },
  sectionTitle: {
    fontFamily: font.serif,
    fontSize: 15.5,
    fontWeight: '600',
    color: colors.ink,
    marginTop: space(7),
    marginBottom: space(3),
  },
});
