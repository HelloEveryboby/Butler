import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import React, { useEffect, useState } from 'react';
import { Alert, StyleSheet, Text, View } from 'react-native';

import { AppBar, IconButton, PageHeading, Screen } from '../components/layout';
import { Badge, Button, Card, Placeholder, ProgressBar, Row, SectionTitle } from '../components/ui';
import { getEnvironment, recheckEnvironment } from '../services/setupApi';
import { colors, font, space } from '../theme/tokens';
import type { EnvironmentInfo } from '../types';
import type { MainStackParamList } from '../navigation/types';

type Props = NativeStackScreenProps<MainStackParamList, 'Env'>;

export function EnvScreen({ navigation }: Props): React.JSX.Element {
  const [env, setEnv] = useState<EnvironmentInfo | null>(null);
  const [health, setHealth] = useState('—');
  const [checking, setChecking] = useState(false);

  useEffect(() => {
    let alive = true;
    void getEnvironment().then((info) => {
      if (!alive) return;
      setEnv(info);
      setHealth(info.health);
    });
    return () => {
      alive = false;
    };
  }, []);

  const recheck = async (): Promise<void> => {
    setChecking(true);
    const result = await recheckEnvironment();
    setHealth(result.health);
    setChecking(false);
    Alert.alert('体检完成', `健康 ${result.health} · ${result.at}`);
  };

  return (
    <Screen
      header={<AppBar right={<IconButton name="x" label="返回" onPress={() => navigation.goBack()} />} />}
    >
      <PageHeading
        eyebrow="环境与资源"
        title="装了什么，够不够用"
        sub="安装的组件、占用空间与自检结果都在这里；改动会写回本机。"
      />

      <Card style={styles.healthCard}>
        <View style={styles.healthTop}>
          <View>
            <Text style={styles.healthLabel}>环境健康</Text>
            <Text style={styles.healthValue}>{health}</Text>
          </View>
          <Badge label="可用" tone="ok" />
        </View>
        <View style={styles.healthActions}>
          <View style={styles.healthBtn}>
            <Button
              label={checking ? '体检中…' : '重新体检'}
              variant="secondary"
              icon="activity"
              onPress={() => void recheck()}
              loading={checking}
            />
          </View>
        </View>
        <Text style={styles.healthHint}>
          最近体检 {env ? env.lastCheck : '—'} · 网关 {env ? env.gateway : '—'}
        </Text>
      </Card>

      <SectionTitle title="存储" meta={env ? `可用 ${env.storageFree}` : ''} />
      <Card style={styles.storageCard}>
        <View style={styles.storageTop}>
          <Text style={styles.storageUsed}>{env ? env.storageUsed : '—'}</Text>
          <Text style={styles.storageHint}>已用于运行时、模型与技能包</Text>
        </View>
        <ProgressBar value={0.028} height={8} />
      </Card>

      <SectionTitle title="已安装组件" meta={env ? `${env.components.length}` : ''} />
      <Card style={styles.listCard}>
        {(env ? env.components : []).map((item, index, list) => (
          <Row
            key={item.id}
            icon={item.state === 'ok' ? 'check' : 'power'}
            iconTone={item.state === 'ok' ? 'accent' : 'plain'}
            title={item.name}
            sub={`${item.version} · ${item.size} · ${item.note}`}
            right={<Badge label={item.state === 'ok' ? '正常' : '未启用'} tone={item.state === 'ok' ? 'ok' : 'idle'} />}
            last={index === list.length - 1}
          />
        ))}
        {!env ? (
          <View style={styles.empty}>
            <Text style={styles.emptyText}>正在读取组件清单…</Text>
          </View>
        ) : null}
      </Card>

      <SectionTitle title="下一版" />
      <Placeholder title="增量更新与回滚">
        组件级版本对比、增量下载与回滚到上一个可用版本（POST /api/env/update）。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  healthCard: { gap: 10 },
  healthTop: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between' },
  healthLabel: { fontFamily: font.body, fontSize: 11.5, color: colors.muted },
  healthValue: {
    fontFamily: font.serif,
    fontSize: 30,
    fontWeight: '600',
    color: colors.ink,
    marginTop: 2,
  },
  healthActions: { flexDirection: 'row', gap: 8 },
  healthBtn: { flex: 1 },
  healthHint: { fontFamily: font.mono, fontSize: 10, color: colors.muted },
  storageCard: { gap: 8 },
  storageTop: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between' },
  storageUsed: { fontFamily: font.serif, fontSize: 20, fontWeight: '600', color: colors.ink },
  storageHint: { fontFamily: font.body, fontSize: 10.5, color: colors.muted },
  listCard: { padding: 0 },
  empty: { padding: space(5), alignItems: 'center' },
  emptyText: { fontFamily: font.body, fontSize: 12, color: colors.muted },
});
