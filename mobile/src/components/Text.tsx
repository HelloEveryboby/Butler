import { StyleSheet, Text as RNText, type TextProps } from 'react-native';
import { colors, fonts, type } from '../theme/tokens';

export type TextVariant =
  | 'display'
  | 'title'
  | 'heading'
  | 'subheading'
  | 'body'
  | 'bodyStrong'
  | 'small'
  | 'micro'
  | 'label'
  | 'mono'
  | 'monoSmall'
  | 'monoLarge'
  | 'number';

interface Props extends TextProps {
  variant?: TextVariant;
  color?: string;
  align?: 'left' | 'center' | 'right';
}

/**
 * 字号严格取 HIG 的 Large Title / Title 1–3 / Headline / Body / Subhead / Footnote / Caption。
 * 不再使用自定义衬线字体：系统字体才能跟随动态字体与语言切换。
 */
export function Text({ variant = 'body', color = colors.ink, align, style, ...rest }: Props) {
  return <RNText {...rest} style={[styles.base, styles[variant], { color, textAlign: align }, style]} />;
}

const styles = StyleSheet.create({
  base: {
    fontFamily: fonts.sans,
    includeFontPadding: false,
  },
  display: type.largeTitle,
  title: type.title1,
  heading: type.title2,
  subheading: type.title3,
  body: type.body,
  bodyStrong: type.headline,
  small: type.subhead,
  micro: type.caption1,
  label: {
    ...type.footnote,
    fontWeight: '600',
    letterSpacing: 0.5,
  },
  mono: {
    fontFamily: fonts.mono,
    ...type.subhead,
    fontVariant: ['tabular-nums'],
  },
  monoSmall: {
    fontFamily: fonts.mono,
    ...type.caption1,
    fontVariant: ['tabular-nums'],
  },
  monoLarge: {
    fontFamily: fonts.mono,
    ...type.largeTitle,
    fontWeight: '600',
    letterSpacing: -1,
    fontVariant: ['tabular-nums'],
  },
  number: {
    fontFamily: fonts.mono,
    ...type.title1,
    fontVariant: ['tabular-nums'],
  },
});
