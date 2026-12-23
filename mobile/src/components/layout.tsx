import { LinearGradient } from 'expo-linear-gradient';
import React from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
  type KeyboardTypeOptions,
  type StyleProp,
  type ViewStyle,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { colors, font, fontSize, radius, space } from '../theme/tokens';
import { Icon, type IconName } from './Icon';

/** 页面外壳：安全区 + 可滚动内容 + 可选的底部吸底操作区 */
export function Screen({
  header,
  footer,
  children,
  contentStyle,
}: {
  header?: React.ReactNode;
  footer?: React.ReactNode;
  children: React.ReactNode;
  contentStyle?: StyleProp<ViewStyle>;
}): React.JSX.Element {
  const insets = useSafeAreaInsets();
  return (
    <View style={styles.root}>
      <View style={{ paddingTop: insets.top }}>{header}</View>
      <ScrollView
        style={styles.scroll}
        contentContainerStyle={[
          styles.content,
          { paddingBottom: footer ? 132 : 28 + insets.bottom },
          contentStyle,
        ]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        {children}
      </ScrollView>
      {footer ? (
        <View style={styles.footerWrap} pointerEvents="box-none">
          <LinearGradient
            colors={['rgba(250,248,244,0)', colors.paper]}
            style={StyleSheet.absoluteFill}
            pointerEvents="none"
          />
          <View
            style={[styles.footerInner, { paddingBottom: 12 + insets.bottom }]}
            pointerEvents="box-none"
          >
            {footer}
          </View>
        </View>
      ) : null}
    </View>
  );
}

export function AppBar({
  right,
  tag = '本地',
}: {
  right?: React.ReactNode;
  tag?: string;
}): React.JSX.Element {
  return (
    <View style={styles.appbar}>
      <View style={styles.brand}>
        <View style={styles.brandMark} />
        <Text style={styles.brandName}>Butler</Text>
        <View style={styles.brandTag}>
          <Text style={styles.brandTagText}>{tag}</Text>
        </View>
      </View>
      {right ? <View style={styles.appbarRight}>{right}</View> : null}
    </View>
  );
}

export function IconButton({
  name,
  onPress,
  label,
  disabled = false,
  tone = 'plain',
}: {
  name: IconName;
  onPress?: () => void;
  label: string;
  disabled?: boolean;
  tone?: 'plain' | 'accent';
}): React.JSX.Element {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled || !onPress}
      accessibilityLabel={label}
      accessibilityRole="button"
      style={({ pressed }) => [
        styles.iconBtn,
        tone === 'accent' ? styles.iconBtnAccent : null,
        pressed ? styles.iconBtnPressed : null,
        disabled || !onPress ? { opacity: 0.4 } : null,
      ]}
    >
      <Icon name={name} size={18} color={tone === 'accent' ? colors.accent : colors.inkSoft} />
    </Pressable>
  );
}

export function PageHeading({
  eyebrow,
  title,
  sub,
  center = false,
}: {
  eyebrow?: string;
  title: string;
  sub?: string;
  center?: boolean;
}): React.JSX.Element {
  return (
    <View style={[styles.heading, center ? styles.headingCenter : null]}>
      {eyebrow ? <Text style={styles.eyebrow}>{eyebrow}</Text> : null}
      <Text style={[styles.pageTitle, center ? styles.textCenter : null]}>{title}</Text>
      {sub ? <Text style={[styles.pageSub, center ? styles.textCenter : null]}>{sub}</Text> : null}
    </View>
  );
}

export function StepBar({
  step,
  total = 5,
  onBack,
}: {
  step: number;
  total?: number;
  onBack?: () => void;
}): React.JSX.Element {
  return (
    <View style={styles.stepBar}>
      <Pressable
        onPress={onBack}
        disabled={!onBack}
        accessibilityLabel="上一步"
        style={[styles.stepBack, onBack ? null : { opacity: 0 }]}
      >
        <Icon name="chevron-left" size={18} color={colors.inkSoft} />
      </Pressable>
      <View style={styles.steps}>
        {Array.from({ length: total }).map((_, index) => {
          const number = index + 1;
          return (
            <View
              key={number}
              style={[
                styles.stepSegment,
                number < step ? styles.stepSegmentDone : null,
                number === step ? styles.stepSegmentNow : null,
              ]}
            />
          );
        })}
      </View>
      <Text style={styles.stepLabel}>{`${step} / ${total}`}</Text>
    </View>
  );
}

export function Mark({
  icon,
  size = 66,
}: {
  icon: IconName;
  size?: number;
}): React.JSX.Element {
  return (
    <View
      style={[
        styles.mark,
        { width: size, height: size, borderRadius: size / 2 },
      ]}
    >
      <Icon name={icon} size={size * 0.45} color={colors.accent} />
    </View>
  );
}

export function Field({
  label,
  value,
  onChangeText,
  placeholder,
  secure = false,
  error,
  hint,
  right,
  keyboardType,
}: {
  label: string;
  value: string;
  onChangeText: (text: string) => void;
  placeholder?: string;
  secure?: boolean;
  error?: string;
  hint?: string;
  right?: React.ReactNode;
  keyboardType?: KeyboardTypeOptions;
}): React.JSX.Element {
  return (
    <View style={styles.field}>
      <Text style={styles.fieldLabel}>{label}</Text>
      <View style={[styles.fieldBox, error ? styles.fieldBoxBad : null]}>
        <TextInput
          value={value}
          onChangeText={onChangeText}
          placeholder={placeholder}
          placeholderTextColor="#a9a29a"
          secureTextEntry={secure}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType={keyboardType}
          style={styles.fieldInput}
        />
        {right}
      </View>
      {error ? (
        <Text style={styles.fieldError}>{error}</Text>
      ) : hint ? (
        <Text style={styles.fieldHint}>{hint}</Text>
      ) : null}
    </View>
  );
}

export function SwitchRow({
  title,
  sub,
  value,
  onValueChange,
  disabled = false,
}: {
  title: string;
  sub?: string;
  value: boolean;
  onValueChange: (next: boolean) => void;
  disabled?: boolean;
}): React.JSX.Element {
  return (
    <View style={styles.switchRow}>
      <View style={styles.switchMain}>
        <Text style={styles.switchTitle}>{title}</Text>
        {sub ? <Text style={styles.switchSub}>{sub}</Text> : null}
      </View>
      <Switch
        value={value}
        onValueChange={onValueChange}
        disabled={disabled}
        trackColor={{ false: colors.lineStrong, true: colors.accent }}
        thumbColor={colors.paper2}
        ios_backgroundColor={colors.lineStrong}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.paper },
  scroll: { flex: 1 },
  content: { paddingHorizontal: space(5), paddingTop: 4 },
  footerWrap: { position: 'absolute', left: 0, right: 0, bottom: 0 },
  footerInner: { paddingHorizontal: space(5), paddingTop: 12, gap: 8 },
  appbar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space(5),
    paddingTop: 2,
    paddingBottom: 10,
  },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 9 },
  brandMark: {
    width: 9,
    height: 9,
    borderRadius: 5,
    backgroundColor: colors.accent,
  },
  brandName: {
    fontFamily: font.serif,
    fontSize: 17,
    fontWeight: '600',
    letterSpacing: 1,
    color: colors.ink,
  },
  brandTag: {
    backgroundColor: colors.accentSoft,
    borderRadius: 5,
    paddingHorizontal: 5,
    paddingVertical: 2,
  },
  brandTagText: { fontFamily: font.mono, fontSize: 9.5, color: colors.accent },
  appbarRight: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  iconBtn: {
    width: 34,
    height: 34,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.paper2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconBtnAccent: { borderColor: colors.accentSoft, backgroundColor: colors.accentSoft },
  iconBtnPressed: { opacity: 0.7 },
  heading: { paddingTop: 6, paddingBottom: 18 },
  headingCenter: { alignItems: 'center' },
  eyebrow: {
    fontFamily: font.mono,
    fontSize: 10.5,
    letterSpacing: 1.2,
    color: colors.muted,
    textTransform: 'uppercase',
  },
  pageTitle: {
    fontFamily: font.serif,
    fontSize: fontSize.display,
    fontWeight: '600',
    lineHeight: 34,
    color: colors.ink,
    marginTop: 6,
  },
  pageSub: {
    fontFamily: font.body,
    fontSize: 12.5,
    lineHeight: 19,
    color: colors.muted,
    marginTop: 7,
  },
  textCenter: { textAlign: 'center' },
  stepBar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingHorizontal: space(5),
    paddingBottom: 12,
  },
  stepBack: {
    width: 34,
    height: 34,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.paper2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  steps: { flex: 1, flexDirection: 'row', gap: 4 },
  stepSegment: {
    flex: 1,
    height: 3,
    borderRadius: 2,
    backgroundColor: colors.line,
  },
  stepSegmentDone: { backgroundColor: colors.accent, opacity: 0.4 },
  stepSegmentNow: { backgroundColor: colors.accent, opacity: 1 },
  stepLabel: { fontFamily: font.mono, fontSize: 10, color: colors.muted },
  mark: {
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
    alignSelf: 'center',
  },
  field: { marginBottom: 14 },
  fieldLabel: { fontFamily: font.body, fontSize: 11.5, color: colors.muted, marginBottom: 5 },
  fieldBox: {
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
  fieldBoxBad: { borderColor: colors.bad, backgroundColor: '#fff8f7' },
  fieldInput: {
    flex: 1,
    fontFamily: font.body,
    fontSize: 13.5,
    color: colors.ink,
    padding: 0,
  },
  fieldHint: { fontFamily: font.body, fontSize: 10.5, color: colors.muted, marginTop: 5, lineHeight: 16 },
  fieldError: { fontFamily: font.body, fontSize: 10.5, color: colors.bad, marginTop: 5 },
  switchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 10,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.line,
  },
  switchMain: { flex: 1 },
  switchTitle: { fontFamily: font.body, fontSize: 13, color: colors.ink },
  switchSub: { fontFamily: font.body, fontSize: 11, color: colors.muted, marginTop: 2 },
});
