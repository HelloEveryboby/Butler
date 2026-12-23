import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { AppBar, PageHeading, Screen, StepBar } from '../components/layout';
import { Icon } from '../components/Icon';
import { Badge, Button, Card, Placeholder } from '../components/ui';
import { delay, fixCheck, runEnvChecks } from '../services/setupApi';
import { colors, font, radius, space } from '../theme/tokens';
import type { CheckResult } from '../types';
import type { SetupStackParamList } from '../navigation/types';

type Props = NativeStackScreenProps<SetupStackParamList, 'EnvCheck'>;

export function EnvCheckScreen({ navigation }: Props): React.JSX.Element {
  const [checks, setChecks] = useState<CheckResult[]>([]);
  const [scanning, setScanning] = useState(true);
  const [fixingId, setFixingId] = useState<string | null>(null);

  const scan = useCallback(async () => {
    setScanning(true);
    setChecks([]);
    const result = await runEnvChecks();
    for (const check of result) {
      setChecks((prev) => [...prev, check]);
      await delay(140);
    }
    setScanning(false);
  }, []);

  useEffect(() => {
    void scan();
  }, [scan]);

  const handleFix = async (id: string): Promise<void> => {
    setFixingId(id);
    const updated = await fixCheck(id);
    setChecks((prev) => prev.map((check) => (check.id === id ? updated : check)));
    setFixingId(null);
  };

  const blocked = checks.some((check) => check.state === 'fix');
  const okCount = checks.filter((check) => check.state === 'ok').length;
  const warnCount = checks.filter((check) => check.state === 'warn').length;

  return (
    <Screen
      header={
        <>
          <AppBar tag="安装" />
          <StepBar step={2} onBack={() => navigation.goBack()} />
        </>
      }
      footer={
        <>
          <Button
            label="继续选择资源包"
            disabled={scanning || blocked}
            onPress={() => navigation.navigate('Plan')}
          />
          <Text style={styles.note}>
            {blocked ? '有 1 项问题需要先修复' : '建议项不影响继续，安装时会自动处理'}
          </Text>
        </>
      }
    >
      <PageHeading
        eyebrow="第 2 步 · 环境检测"
        title="先看清楚缺什么"
        sub="逐项检测本机是否满足运行条件，能自动修的会直接修。"
      />

      <Card style={styles.summary}>
        <View style={styles.summaryTop}>
          <Text style={styles.summaryTitle}>{scanning ? '正在检测…' : '检测完成'}</Text>
          {scanning ? (
            <ActivityIndicator size="small" color={colors.accent} />
          ) : (
            <Badge label={`${okCount} 项通过`} tone="ok" />
          )}
        </View>
        {!scanning ? (
          <Text style={styles.summarySub}>
            {`建议项 ${warnCount} 个 · ${blocked ? '仍有 1 项待修复' : '没有阻塞项'}`}
          </Text>
        ) : null}
        <View style={styles.summaryBar}>
          <View
            style={[
              styles.summaryFill,
              { width: `${checks.length === 0 ? 6 : (checks.length / 6) * 100}%` },
            ]}
          />
        </View>
      </Card>

      <View style={styles.list}>
        {checks.map((check) => (
          <View
            key={check.id}
            style={[styles.checkRow, check.state === 'fix' ? styles.checkRowFix : null]}
          >
            <View style={styles.checkIcon}>
              <Icon name={check.icon} size={17} color={colors.inkSoft} />
            </View>
            <View style={styles.checkMain}>
              <Text style={styles.checkTitle}>{check.title}</Text>
              <Text style={styles.checkDetail}>{check.detail}</Text>
            </View>
            {fixingId === check.id ? (
              <ActivityIndicator size="small" color={colors.accent} />
            ) : check.state === 'fix' ? (
              <Pressable style={styles.fixBtn} onPress={() => void handleFix(check.id)}>
                <Text style={styles.fixText}>{check.action ?? '修复'}</Text>
              </Pressable>
            ) : (
              <Badge
                label={check.state === 'ok' ? '通过' : '建议'}
                tone={check.state === 'ok' ? 'ok' : 'warn'}
              />
            )}
          </View>
        ))}

        {scanning || checks.length < 6 ? (
          <View style={styles.checkRow}>
            <ActivityIndicator size="small" color={colors.accent} />
            <Text style={styles.scanningText}>
              {checks.length >= 6 ? '汇总结果…' : `正在检测第 ${checks.length + 1} 项…`}
            </Text>
          </View>
        ) : null}
      </View>

      <Text style={styles.sectionTitle}>检测说明</Text>
      <Placeholder title="深度诊断">
        v2 会加入端口占用、镜像连通性逐条测速与日志导出（GET /api/setup/diagnostics）。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  note: { textAlign: 'center', fontFamily: font.body, fontSize: 10.5, color: colors.muted },
  summary: { gap: 6 },
  summaryTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  summaryTitle: { fontFamily: font.serif, fontSize: 15, fontWeight: '600', color: colors.ink },
  summarySub: { fontFamily: font.body, fontSize: 11.5, color: colors.muted },
  summaryBar: {
    marginTop: 6,
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.paper3,
    overflow: 'hidden',
  },
  summaryFill: { height: 4, borderRadius: 2, backgroundColor: colors.accent },
  list: { marginTop: space(4), gap: 8 },
  checkRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 11,
    padding: 12,
    borderRadius: radius.sm + 2,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.paper2,
  },
  checkRowFix: { borderColor: '#e6cdab', backgroundColor: '#fffaf2' },
  checkIcon: {
    width: 32,
    height: 32,
    borderRadius: 10,
    backgroundColor: colors.paper3,
    alignItems: 'center',
    justifyContent: 'center',
  },
  checkMain: { flex: 1 },
  checkTitle: { fontFamily: font.body, fontSize: 13, fontWeight: '600', color: colors.ink },
  checkDetail: { fontFamily: font.body, fontSize: 11, color: colors.muted, marginTop: 2 },
  fixBtn: {
    paddingHorizontal: 10,
    height: 28,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: colors.warn,
    alignItems: 'center',
    justifyContent: 'center',
  },
  fixText: { fontFamily: font.body, fontSize: 11.5, color: colors.warn },
  scanningText: { fontFamily: font.body, fontSize: 12, color: colors.muted },
  sectionTitle: {
    fontFamily: font.serif,
    fontSize: 15.5,
    fontWeight: '600',
    color: colors.ink,
    marginTop: space(7),
    marginBottom: space(3),
  },
});
