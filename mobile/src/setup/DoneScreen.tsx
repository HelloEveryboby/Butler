import React from 'react';
import { StyleSheet, Text } from 'react-native';

import { AppBar, Mark, PageHeading, Screen, StepBar } from '../components/layout';
import { Button, Card, Placeholder, Row } from '../components/ui';
import { PLANS } from '../data/mock';
import { useSetup } from '../state/SetupContext';
import { colors, font, space } from '../theme/tokens';

export function DoneScreen(): React.JSX.Element {
  const { planId, queue, config, complete } = useSetup();
  const plan = PLANS.find((item) => item.id === planId);

  return (
    <Screen
      header={
        <>
          <AppBar tag="安装" />
          <StepBar step={5} />
        </>
      }
      footer={
        <>
          <Button label="进入 Butler" onPress={complete} />
          <Text style={styles.note}>之后可以在「我的 · 环境与资源」里体检或补装</Text>
        </>
      }
    >
      <Mark icon="check" />
      <PageHeading
        title="环境就绪"
        sub={`已安装 ${queue.length > 0 ? queue.length : 5} 个组件，管家可以在本机接管了。`}
        center
      />

      <Card style={styles.summary}>
        <Row title="资源包" sub={plan ? plan.name : '标准'} right={<Text style={styles.value}>{plan ? plan.size : '1.2 GB'}</Text>} />
        <Row title="默认模型" sub={config.model} right={<Text style={styles.value}>{config.provider === 'local' ? '本地' : config.provider}</Text>} />
        <Row title="本地网关" sub="127.0.0.1:8787" right={<Text style={styles.value}>已启动</Text>} />
        <Row title="工作目录" sub={config.workDir} last right={<Text style={styles.value}>已写入</Text>} />
      </Card>

      <Text style={styles.sectionTitle}>接下来</Text>
      <Card style={styles.nextCard}>
        <Row icon="message-circle" iconTone="accent" title="和管家说第一句话" sub="它已经能读日程、记账与记忆" />
        <Row icon="grid" iconTone="accent" title="看看已安装的技能" sub="17 个技能，随时可以停用" />
        <Row icon="bell" title="调整提醒方式" sub="通知、语音与外部动作确认" last />
      </Card>

      <Text style={styles.sectionTitle}>下一版</Text>
      <Placeholder title="自检报告">
        安装完成后生成一份可分享的体检报告，并支持一键回滚到上一个可用版本。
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
  summary: { padding: 0, marginTop: space(2) },
  value: { fontFamily: font.mono, fontSize: 11, color: colors.muted },
  sectionTitle: {
    fontFamily: font.serif,
    fontSize: 15.5,
    fontWeight: '600',
    color: colors.ink,
    marginTop: space(7),
    marginBottom: space(3),
  },
  nextCard: { padding: 0 },
});
