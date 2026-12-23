import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { Icon } from '../components/Icon';
import { AppBar, PageHeading, Screen, StepBar } from '../components/layout';
import { Badge, Button, Card, Placeholder } from '../components/ui';
import { getPlans, getQueue } from '../services/setupApi';
import { useSetup } from '../state/SetupContext';
import { colors, font, radius, space } from '../theme/tokens';
import type { Plan, PlanId } from '../types';
import type { SetupStackParamList } from '../navigation/types';

type Props = NativeStackScreenProps<SetupStackParamList, 'Plan'>;

export function PlanScreen({ navigation }: Props): React.JSX.Element {
  const { planId, setPlan } = useSetup();
  const [plans, setPlans] = useState<Plan[]>([]);
  const [selected, setSelected] = useState<PlanId>(planId);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let alive = true;
    void getPlans().then((list) => {
      if (!alive) return;
      setPlans(list);
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, []);

  const current = plans.find((plan) => plan.id === selected);

  const handleContinue = async (): Promise<void> => {
    setSubmitting(true);
    const queue = await getQueue(selected);
    setPlan(selected, queue);
    setSubmitting(false);
    navigation.navigate('Install');
  };

  return (
    <Screen
      header={
        <>
          <AppBar tag="安装" />
          <StepBar step={3} onBack={() => navigation.goBack()} />
        </>
      }
      footer={
        <>
          <Button
            label={current ? `下载并安装 · ${current.size}` : '下载并安装'}
            onPress={() => void handleContinue()}
            loading={submitting}
            disabled={loading || !current}
          />
          <Text style={styles.note}>安装过程可暂停；已下载部分不会重复下载</Text>
        </>
      }
    >
      <PageHeading
        eyebrow="第 3 步 · 资源包"
        title="要装多少东西"
        sub="只影响下载体积与可用能力，之后都能增量补装。"
      />

      {loading ? (
        <Card style={styles.loading}>
          <ActivityIndicator size="small" color={colors.accent} />
          <Text style={styles.loadingText}>正在读取可用资源包…</Text>
        </Card>
      ) : (
        plans.map((plan) => {
          const active = plan.id === selected;
          return (
            <Pressable
              key={plan.id}
              onPress={() => setSelected(plan.id)}
              style={[styles.plan, active ? styles.planActive : null]}
              accessibilityRole="radio"
              accessibilityState={{ selected: active }}
            >
              <View style={styles.planHead}>
                <Text style={styles.planName}>{plan.name}</Text>
                {plan.badge ? <Badge label={plan.badge} tone="live" /> : null}
                <Text style={styles.planSize}>{plan.size}</Text>
                <View style={[styles.radio, active ? styles.radioOn : null]}>
                  {active ? <Icon name="check" size={11} color={colors.paper2} /> : null}
                </View>
              </View>
              <Text style={styles.planDesc}>{plan.desc}</Text>
              <View style={styles.planItems}>
                {plan.items.map((item) => (
                  <Text key={item} style={styles.planItem}>
                    {item}
                  </Text>
                ))}
              </View>
            </Pressable>
          );
        })
      )}

      <Text style={styles.sectionTitle}>下载源</Text>
      <Card>
        <View style={styles.sourceRow}>
          <Text style={styles.sourceLabel}>国内镜像 · 清华</Text>
          <Badge label="12 ms" tone="ok" />
        </View>
        <Text style={styles.sourceHint}>可在设置里切换为官方源；内网环境支持自定义镜像地址。</Text>
      </Card>

      <Text style={styles.sectionTitle}>下一版</Text>
      <Placeholder title="自定义资源包">
        勾选单个组件、查看依赖关系（GET /api/setup/catalog），并支持离线包导入。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  note: { textAlign: 'center', fontFamily: font.body, fontSize: 10.5, color: colors.muted },
  loading: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  loadingText: { fontFamily: font.body, fontSize: 12.5, color: colors.muted },
  plan: {
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.md,
    backgroundColor: colors.paper2,
    padding: space(4),
    marginBottom: 8,
  },
  planActive: { borderColor: colors.accent, backgroundColor: '#fdfefc' },
  planHead: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  planName: { fontFamily: font.body, fontSize: 14, fontWeight: '600', color: colors.ink },
  planSize: {
    marginLeft: 'auto',
    fontFamily: font.mono,
    fontSize: 11,
    color: colors.muted,
  },
  radio: {
    width: 18,
    height: 18,
    borderRadius: 9,
    borderWidth: 1.5,
    borderColor: colors.lineStrong,
    alignItems: 'center',
    justifyContent: 'center',
  },
  radioOn: { backgroundColor: colors.accent, borderColor: colors.accent },
  planDesc: { fontFamily: font.body, fontSize: 11.5, color: colors.muted, marginTop: 4 },
  planItems: { flexDirection: 'row', flexWrap: 'wrap', gap: 5, marginTop: 9 },
  planItem: {
    fontFamily: font.body,
    fontSize: 10,
    color: colors.inkSoft,
    backgroundColor: colors.paper3,
    borderRadius: 5,
    paddingHorizontal: 6,
    paddingVertical: 2,
    overflow: 'hidden',
  },
  sectionTitle: {
    fontFamily: font.serif,
    fontSize: 15.5,
    fontWeight: '600',
    color: colors.ink,
    marginTop: space(7),
    marginBottom: space(3),
  },
  sourceRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  sourceLabel: { fontFamily: font.body, fontSize: 13, color: colors.ink },
  sourceHint: { fontFamily: font.body, fontSize: 11, color: colors.muted, marginTop: 6 },
});
