import type { BottomTabNavigationProp } from '@react-navigation/bottom-tabs';
import { useNavigation, type CompositeNavigationProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import React from 'react';
import { Alert, StyleSheet, Text, View } from 'react-native';

import { AppBar, PageHeading, Screen } from '../components/layout';
import { Icon } from '../components/Icon';
import { Card, Placeholder, Row, SectionTitle, StatTriple } from '../components/ui';
import { APP_VERSION, USER } from '../data/mock';
import { colors, font, space } from '../theme/tokens';
import type { MainStackParamList, TabParamList } from '../navigation/types';

type Nav = CompositeNavigationProp<
  BottomTabNavigationProp<TabParamList, 'Me'>,
  NativeStackNavigationProp<MainStackParamList>
>;

export function MeScreen(): React.JSX.Element {
  const navigation = useNavigation<Nav>();
  const placeholder = (title: string): void => {
    Alert.alert(title, '这一页会在下一版接入，当前只保留入口。');
  };

  return (
    <Screen header={<AppBar />}>
      <PageHeading
        eyebrow="占位页 · 本地版"
        title="我的"
        sub="数据留在你自己的设备上，管家只在本机读写。"
      />

      <Card style={styles.profile}>
        <View style={styles.avatar}>
          <Text style={styles.avatarText}>{USER.initial}</Text>
        </View>
        <View style={styles.profileMain}>
          <Text style={styles.name}>{USER.name}</Text>
          <Text style={styles.role}>{`${USER.role} · ${USER.node}`}</Text>
        </View>
        <View style={styles.planTag}>
          <Text style={styles.planText}>{USER.plan}</Text>
        </View>
      </Card>

      <View style={styles.stats}>
        <StatTriple
          items={[
            { value: '17', label: '已装技能' },
            { value: '128', label: '记忆条目' },
            { value: '42.6k', label: '今日 tokens' },
          ]}
        />
      </View>

      <SectionTitle title="管家资产" />
      <Card style={styles.listCard}>
        <Row
          icon="shield"
          iconTone="accent"
          title="环境与资源"
          sub="6 个组件 · 健康 6 / 6"
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => navigation.navigate('Env')}
        />
        <Row
          icon="cpu"
          title="记忆库"
          sub="偏好、事实、项目与人物"
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => placeholder('记忆库')}
        />
        <Row
          icon="file-text"
          title="用量与账单"
          sub="12 月已用 ¥42.8 · 预算 ¥80"
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => placeholder('用量与账单')}
        />
        <Row
          icon="lock"
          title="安全与授权"
          sub="外部动作需确认 · 本地加密"
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => placeholder('安全与授权')}
          last
        />
      </Card>

      <SectionTitle title="偏好" />
      <Card style={styles.listCard}>
        <Row
          icon="settings"
          title="设置"
          sub="连接、通知、语音与外观"
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => placeholder('设置')}
        />
        <Row
          icon="info"
          title="关于 Butler"
          sub={APP_VERSION}
          right={<Icon name="chevron-right" size={16} color={colors.lineStrong} />}
          onPress={() => placeholder('关于')}
          last
        />
      </Card>

      <SectionTitle title="下一版" />
      <Placeholder title="账号与多设备同步">
        可选账号、端到端加密同步与设备配对（POST /api/devices/pair），仍以本地优先为前提。
      </Placeholder>

      <Text style={styles.footer}>Butler · 本地优先 · 数据不出设备</Text>
    </Screen>
  );
}

const styles = StyleSheet.create({
  profile: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  avatar: {
    width: 46,
    height: 46,
    borderRadius: 23,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarText: { fontFamily: font.serif, fontSize: 18, color: colors.accent },
  profileMain: { flex: 1 },
  name: { fontFamily: font.serif, fontSize: 17, fontWeight: '600', color: colors.ink },
  role: { fontFamily: font.body, fontSize: 11.5, color: colors.muted, marginTop: 2 },
  planTag: {
    backgroundColor: colors.accentSoft,
    borderRadius: 999,
    paddingHorizontal: 9,
    paddingVertical: 4,
  },
  planText: { fontFamily: font.body, fontSize: 10.5, color: colors.accent },
  stats: { marginTop: space(2.5) },
  listCard: { padding: 0 },
  footer: {
    marginTop: space(5),
    textAlign: 'center',
    fontFamily: font.body,
    fontSize: 10.5,
    color: colors.muted,
  },
});
