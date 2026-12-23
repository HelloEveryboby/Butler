import React, { useMemo, useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';

import { AppBar, IconButton, PageHeading, Screen } from '../components/layout';
import { Icon } from '../components/Icon';
import { Badge, Card, Placeholder, Row, SectionTitle } from '../components/ui';
import { SKILLS } from '../data/mock';
import { colors, font, radius, space } from '../theme/tokens';
import type { SkillSummary } from '../types';

const STATE_META: Record<SkillSummary['state'], { label: string; tone: 'live' | 'idle' }> = {
  running: { label: '运行中', tone: 'live' },
  installed: { label: '已安装', tone: 'idle' },
  idle: { label: '未启用', tone: 'idle' },
};

export function SkillsScreen(): React.JSX.Element {
  const [query, setQuery] = useState('');

  const list = useMemo(() => {
    const keyword = query.trim();
    if (!keyword) return SKILLS;
    return SKILLS.filter(
      (skill) =>
        skill.name.includes(keyword) || skill.desc.includes(keyword) || skill.id.includes(keyword),
    );
  }, [query]);

  return (
    <Screen header={<AppBar right={<IconButton name="sliders" label="筛选" onPress={undefined} />} />}>
      <PageHeading
        eyebrow="占位页 · 17 个已安装"
        title="技能"
        sub="一个文件夹 = 一个技能，安装与卸载都在本地完成。"
      />

      <View style={styles.search}>
        <Icon name="search" size={16} color={colors.muted} />
        <TextInput
          value={query}
          onChangeText={setQuery}
          placeholder="搜索技能名或能力"
          placeholderTextColor="#a9a29a"
          style={styles.searchInput}
          autoCorrect={false}
          autoCapitalize="none"
        />
      </View>

      <SectionTitle title="技能库" meta={`${list.length}`} />
      <Card style={styles.listCard}>
        {list.map((skill, index) => {
          const meta = STATE_META[skill.state];
          return (
            <Row
              key={skill.id}
              icon={skill.icon}
              iconTone="accent"
              title={skill.name}
              sub={`${skill.desc} · v${skill.version}`}
              right={<Badge label={meta.label} tone={meta.tone} />}
              last={index === list.length - 1}
            />
          );
        })}
        {list.length === 0 ? (
          <View style={styles.empty}>
            <Text style={styles.emptyTitle}>没有匹配的技能</Text>
            <Text style={styles.emptySub}>换个关键词试试</Text>
          </View>
        ) : null}
      </Card>

      <SectionTitle title="下一版" />
      <Placeholder title="技能详情与工坊">
        技能详情页（能力清单、权限、运行日志）、安装 / 卸载与本地技能开发（POST /api/skills/install）。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    height: 42,
    paddingHorizontal: 12,
    borderRadius: radius.sm,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.paper2,
  },
  searchInput: { flex: 1, fontFamily: font.body, fontSize: 13.5, color: colors.ink, padding: 0 },
  listCard: { padding: 0 },
  empty: { padding: space(6), alignItems: 'center' },
  emptyTitle: { fontFamily: font.body, fontSize: 13, color: colors.inkSoft },
  emptySub: { fontFamily: font.body, fontSize: 11.5, color: colors.muted, marginTop: 3 },
});
