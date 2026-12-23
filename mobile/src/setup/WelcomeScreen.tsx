import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import React from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { AppBar, Mark, PageHeading, Screen, StepBar } from '../components/layout';
import { Button, Card, Placeholder, StatTriple } from '../components/ui';
import { colors, font, space } from '../theme/tokens';
import type { SetupStackParamList } from '../navigation/types';

type Props = NativeStackScreenProps<SetupStackParamList, 'Welcome'>;

const STEPS = [
  { index: '01', text: '检测系统版本、磁盘、网络与权限，先说清楚缺什么' },
  { index: '02', text: '按你选的资源包下载并安装组件，可暂停、可续传' },
  { index: '03', text: '填模型密钥、工作目录与访问令牌，然后进入主界面' },
];

export function WelcomeScreen({ navigation }: Props): React.JSX.Element {
  return (
    <Screen
      header={
        <>
          <AppBar tag="安装" />
          <StepBar step={1} />
        </>
      }
      footer={
        <>
          <Button label="开始环境检测" onPress={() => navigation.navigate('EnvCheck')} />
          <Text style={styles.note}>检测只读环境信息，不会修改任何文件</Text>
        </>
      }
    >
      <Mark icon="box" />
      <PageHeading
        title="先把环境安顿好"
        sub="Butler 在本机运行：装好运行时、本地模型与技能包，再填 3 项配置，之后不联网也能用。"
        center
      />

      <StatTriple
        items={[
          { value: '1.2 GB', label: '需要空间' },
          { value: '约 3 分钟', label: '首次安装' },
          { value: '本地', label: '数据不出设备' },
        ]}
      />

      <Text style={styles.sectionTitle}>这一步会发生什么</Text>
      <Card>
        {STEPS.map((step, index) => (
          <View key={step.index} style={[styles.step, index === STEPS.length - 1 ? styles.stepLast : null]}>
            <Text style={styles.stepIndex}>{step.index}</Text>
            <Text style={styles.stepText}>{step.text}</Text>
          </View>
        ))}
      </Card>

      <Text style={styles.tip}>
        已有正在运行的 Butler 节点？完成初始化后可在「我的 · 环境与资源」里切换连接。
      </Text>

      <Text style={styles.sectionTitle}>下一版</Text>
      <Placeholder title="配置导入">
        扫码或从备份文件恢复已有配置（POST /api/setup/import），跳过重复下载。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  note: {
    textAlign: 'center',
    fontFamily: font.body,
    fontSize: 10.5,
    color: colors.muted,
  },
  sectionTitle: {
    fontFamily: font.serif,
    fontSize: 15.5,
    fontWeight: '600',
    color: colors.ink,
    marginTop: space(7),
    marginBottom: space(3),
  },
  step: {
    flexDirection: 'row',
    gap: 10,
    alignItems: 'flex-start',
    paddingVertical: 9,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.line,
  },
  stepLast: { borderBottomWidth: 0 },
  stepIndex: {
    fontFamily: font.mono,
    fontSize: 10,
    color: colors.accent,
    backgroundColor: colors.accentSoft,
    borderRadius: 4,
    paddingHorizontal: 5,
    paddingVertical: 2,
    overflow: 'hidden',
  },
  stepText: {
    flex: 1,
    fontFamily: font.body,
    fontSize: 12.5,
    lineHeight: 19,
    color: colors.inkSoft,
  },
  tip: {
    marginTop: space(3),
    fontFamily: font.body,
    fontSize: 11.5,
    lineHeight: 18,
    color: colors.muted,
  },
});
