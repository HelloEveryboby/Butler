import type { BottomTabNavigationProp } from '@react-navigation/bottom-tabs';
import { useNavigation, type CompositeNavigationProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import React, { useEffect, useState } from 'react';
import { Alert, StyleSheet, Text, View } from 'react-native';

import { Icon } from '../components/Icon';
import { AppBar, IconButton, PageHeading, Screen } from '../components/layout';
import { Badge, Card, Placeholder, Row, SectionTitle } from '../components/ui';
import { TODAY_ACTIVITY, TODAY_SCHEDULE } from '../data/mock';
import { getEnvironment } from '../services/setupApi';
import { colors, font, space } from '../theme/tokens';
import type { EnvironmentInfo } from '../types';
import type { MainStackParamList, TabParamList } from '../navigation/types';

type Nav = CompositeNavigationProp<
  BottomTabNavigationProp<TabParamList, 'Today'>,
  NativeStackNavigationProp<MainStackParamList>
>;

export function TodayScreen(): React.JSX.Element {
  const navigation = useNavigation<Nav>();
  const [env, setEnv] = useState<EnvironmentInfo | null>(null);

  useEffect(() => {
    let alive = true;
    void getEnvironment().then((info) => {
      if (alive) setEnv(info);
    });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <Screen
      header={
        <AppBar
          right={
            <IconButton
              name="bell"
              label="消息"
              onPress={() => Alert.alert('消息', '消息中心将在 v2 接入。')}
            />
          }
        />
      }
    >
      <PageHeading
        eyebrow="12 月 23 日 · 周三"
        title="早上好，李明"
        sub="今天 4 个安排，2 件事等你确认"
      />

      <Card style={styles.envCard}>
        <View style={styles.envMark}>
          <Icon name="shield" size={18} color={colors.accent} />
        </View>
        <View style={styles.envMain}>
          <Text style={styles.envTitle}>{`运行环境 · 健康 ${env ? env.health : '—'}`}</Text>
          <Text style={styles.envSub}>
            {env ? `${env.components.length} 个组件 · 最近体检 ${env.lastCheck}` : '正在读取环境…'}
          </Text>
        </View>
        <Text style={styles.link} onPress={() => navigation.navigate('Env')}>
          管理
        </Text>
      </Card>

      <SectionTitle title="快捷入口" />
      <Card style={styles.listCard}>
        <Row
          icon="message-circle"
          iconTone="accent"
          title="对话"
          sub="记账、日程、找东西"
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => navigation.navigate('Chat')}
        />
        <Row
          icon="grid"
          iconTone="accent"
          title="技能"
          sub="17 个已安装 · 5 个在运行"
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => navigation.navigate('Skills')}
        />
        <Row
          icon="shield"
          title="环境与资源"
          sub={env ? `${env.storageFree} 可用 · ${env.gateway}` : '读取中…'}
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => navigation.navigate('Env')}
          last
        />
      </Card>

      <SectionTitle title="今日日程" meta="4" />
      <Card style={styles.listCard}>
        {TODAY_SCHEDULE.map((item, index) => (
          <View
            key={item.time}
            style={[styles.schRow, index === TODAY_SCHEDULE.length - 1 ? styles.rowLast : null]}
          >
            <Text style={styles.schTime}>{item.time}</Text>
            <View style={styles.schMain}>
              <Text style={styles.schTitle}>{item.title}</Text>
              <Text style={styles.schSub}>{item.place}</Text>
            </View>
            <Badge label={item.tag} tone="line" />
          </View>
        ))}
      </Card>

      <SectionTitle title="最近活动" />
      <Card style={styles.listCard}>
        {TODAY_ACTIVITY.map((item, index) => (
          <Row
            key={item.title}
            icon={item.icon}
            title={item.title}
            sub={item.desc}
            right={<Text style={styles.mono}>{item.time}</Text>}
            last={index === TODAY_ACTIVITY.length - 1}
          />
        ))}
      </Card>

      <SectionTitle title="下一版" />
      <Placeholder title="今日简报与主动建议">
        接入 GET /api/brief 后，这里按时间流展示管家主动推送的建议卡，可忽略也可一键执行。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  envCard: { flexDirection: 'row', alignItems: 'center', gap: 11 },
  envMark: {
    width: 34,
    height: 34,
    borderRadius: 10,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  envMain: { flex: 1 },
  envTitle: { fontFamily: font.body, fontSize: 13, fontWeight: '600', color: colors.ink },
  envSub: { fontFamily: font.body, fontSize: 11, color: colors.muted, marginTop: 2 },
  link: { fontFamily: font.body, fontSize: 12, color: colors.accent },
  listCard: { padding: 0 },
  schRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: space(3.5),
    paddingVertical: space(3),
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.line,
  },
  rowLast: { borderBottomWidth: 0 },
  schTime: {
    width: 42,
    fontFamily: font.mono,
    fontSize: 11.5,
    color: colors.muted,
  },
  schMain: { flex: 1 },
  schTitle: { fontFamily: font.body, fontSize: 13, color: colors.ink },
  schSub: { fontFamily: font.body, fontSize: 11, color: colors.muted, marginTop: 2 },
  mono: { fontFamily: font.mono, fontSize: 10.5, color: colors.muted },
});
