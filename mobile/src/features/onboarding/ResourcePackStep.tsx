import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { Text } from '../../components/Text';
import { TextField } from '../../components/TextField';
import { PACKS } from '../../lib/packs';
import { colors, radius, space } from '../../theme/tokens';
import type { PackId } from '../../types';

interface Props {
  selected: PackId;
  onSelect: (id: PackId) => void;
  baseUrl: string;
  onChangeBaseUrl: (value: string) => void;
  onNext: () => void;
  onBack: () => void;
}

export function ResourcePackStep({
  selected,
  onSelect,
  baseUrl,
  onChangeBaseUrl,
  onNext,
  onBack,
}: Props) {
  const [advanced, setAdvanced] = useState(false);
  const current = PACKS.find((pack) => pack.id === selected) ?? PACKS[1];

  return (
    <>
      <View style={styles.head}>
        <Text variant="display">选一个刚好的资源包</Text>
        <Text variant="body" color={colors.inkSoft}>
          资源包决定本地能离线使用哪些能力。装好后可以再补下更大的包，已下载的文件不会重复下载。
        </Text>
      </View>

      <View style={styles.cards}>
        {PACKS.map((pack) => {
          const active = pack.id === selected;
          return (
            <Pressable
              key={pack.id}
              onPress={() => onSelect(pack.id)}
              accessibilityRole="radio"
              accessibilityState={{ selected: active }}
              style={({ pressed }) => [
                styles.card,
                active && styles.cardActive,
                { opacity: pressed ? 0.85 : 1 },
              ]}
            >
              <View style={styles.cardTop}>
                <View style={styles.cardTitleRow}>
                  <Text variant="heading">{pack.name}</Text>
                  {pack.recommended ? <Badge label="推荐" tone="accent" /> : null}
                </View>
                <View style={[styles.radio, active && styles.radioActive]}>
                  {active ? <View style={styles.radioDot} /> : null}
                </View>
              </View>
              <Text variant="small" color={colors.muted}>
                {pack.tagline}
              </Text>
              <View style={styles.sizeRow}>
                <Text variant="monoLarge" color={active ? colors.accentInk : colors.ink}>
                  {pack.sizeLabel}
                </Text>
                <Text variant="micro" color={colors.muted}>
                  下载大小
                </Text>
              </View>
              <View style={styles.contents}>
                {pack.contents.map((item) => (
                  <View key={item} style={styles.contentRow}>
                    <Ionicons
                      name="checkmark"
                      size={13}
                      color={active ? colors.accent : colors.faint}
                    />
                    <Text variant="small" color={colors.inkSoft} style={styles.contentText}>
                      {item}
                    </Text>
                  </View>
                ))}
              </View>
            </Pressable>
          );
        })}
      </View>

      <Card tone="alt" style={styles.tip}>
        <Text variant="small" color={colors.inkSoft}>
          安装会先下载到应用目录，再解压内核；模型文件直接落盘。下载完成后会逐个校验大小。
        </Text>
      </Card>

      <Pressable onPress={() => setAdvanced((value) => !value)} style={styles.advancedToggle}>
        <Text variant="small" color={colors.muted}>
          高级：资源服务器
        </Text>
        <Ionicons
          name={advanced ? 'chevron-up' : 'chevron-down'}
          size={14}
          color={colors.muted}
        />
      </Pressable>

      {advanced ? (
        <Card style={styles.advancedCard}>
          <TextField
            label="资源清单地址"
            value={baseUrl}
            onChangeText={onChangeBaseUrl}
            placeholder="http://10.0.2.2:8788"
            autoCapitalize="none"
            autoCorrect={false}
            mono
            hint="会读取该地址下的 /manifest.json。正式包请填写 CDN 地址。"
          />
        </Card>
      ) : null}

      <View style={styles.footerBlock}>
        <Button label={`安装${current.name}包 · ${current.sizeLabel}`} onPress={onNext} fullWidth />
        <Button label="返回" variant="ghost" onPress={onBack} fullWidth />
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  head: {
    gap: space.md,
    paddingTop: space.md,
  },
  cards: {
    gap: space.md,
  },
  card: {
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.lg,
    backgroundColor: colors.surface,
    padding: space.lg,
    gap: space.sm,
  },
  cardActive: {
    borderColor: colors.accent,
    backgroundColor: colors.accentSoft,
  },
  cardTop: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  cardTitleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
  },
  radio: {
    width: 20,
    height: 20,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.lineStrong,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.surface,
  },
  radioActive: {
    borderColor: colors.accent,
  },
  radioDot: {
    width: 10,
    height: 10,
    borderRadius: radius.pill,
    backgroundColor: colors.accent,
  },
  sizeRow: {
    flexDirection: 'row',
    alignItems: 'baseline',
    gap: space.sm,
    marginTop: space.xs,
  },
  contents: {
    gap: 4,
    marginTop: space.xs,
  },
  contentRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 6,
  },
  contentText: {
    flex: 1,
    lineHeight: 19,
  },
  tip: {
    borderStyle: 'dashed',
  },
  advancedToggle: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    alignSelf: 'flex-start',
    paddingVertical: 4,
  },
  advancedCard: {
    gap: space.md,
  },
  footerBlock: {
    gap: space.sm,
    paddingTop: space.sm,
  },
});
