import React, { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { AppBar, IconButton, PageHeading, Screen } from '../components/layout';
import { Badge, Card, Placeholder, SectionTitle } from '../components/ui';
import { TODAY_SCHEDULE } from '../data/mock';
import { colors, font, space } from '../theme/tokens';

const TABS = ['今日', '待办', '定时'] as const;

export function TasksScreen(): React.JSX.Element {
  const [tab, setTab] = useState<(typeof TABS)[number]>('今日');

  return (
    <Screen header={<AppBar right={<IconButton name="plus" label="新建任务" onPress={undefined} />} />}>
      <PageHeading
        eyebrow="占位页 · 4 个安排 · 4 条待办"
        title="任务"
        sub="日程、待办与 cron 定时任务，后续都在这一页管理。"
      />

      <View style={styles.segmented}>
        {TABS.map((item) => {
          const active = item === tab;
          return (
            <Text
              key={item}
              onPress={() => setTab(item)}
              style={[styles.segment, active ? styles.segmentActive : null]}
            >
              {item}
            </Text>
          );
        })}
      </View>

      <SectionTitle title={`${tab}安排`} meta="12 月 23 日" />
      <Card style={styles.listCard}>
        {TODAY_SCHEDULE.map((item, index) => (
          <View
            key={item.time}
            style={[styles.row, index === TODAY_SCHEDULE.length - 1 ? styles.rowLast : null]}
          >
            <Text style={styles.time}>{item.time}</Text>
            <View style={styles.main}>
              <Text style={styles.title}>{item.title}</Text>
              <Text style={styles.sub}>{item.place}</Text>
            </View>
            <Badge label={item.tag} tone="line" />
          </View>
        ))}
      </Card>

      <SectionTitle title="下一版" />
      <Placeholder title="日历 / 待办 / cron">
        月周日历、拖拽改期、待办勾选与定时任务开关（GET /api/tasks、PATCH /api/todos/:id）。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  segmented: {
    flexDirection: 'row',
    gap: 3,
    padding: 4,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.paper3,
  },
  segment: {
    flex: 1,
    textAlign: 'center',
    fontFamily: font.body,
    fontSize: 12.5,
    color: colors.muted,
    paddingVertical: 7,
    borderRadius: 9,
    overflow: 'hidden',
  },
  segmentActive: {
    backgroundColor: colors.paper2,
    color: colors.ink,
    fontWeight: '600',
  },
  listCard: { padding: 0 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: space(3.5),
    paddingVertical: space(3),
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.line,
  },
  rowLast: { borderBottomWidth: 0 },
  time: { width: 42, fontFamily: font.mono, fontSize: 11.5, color: colors.muted },
  main: { flex: 1 },
  title: { fontFamily: font.body, fontSize: 13, color: colors.ink },
  sub: { fontFamily: font.body, fontSize: 11, color: colors.muted, marginTop: 2 },
});
