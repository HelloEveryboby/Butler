import { StyleSheet, Text as RNText, type TextProps } from 'react-native';
import { colors, fonts } from '../theme/tokens';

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

export function Text({ variant = 'body', color = colors.ink, align, style, ...rest }: Props) {
  return <RNText {...rest} style={[styles.base, styles[variant], { color, textAlign: align }, style]} />;
}

const styles = StyleSheet.create({
  base: {
    fontFamily: fonts.sans,
    includeFontPadding: false,
  },
  display: {
    fontFamily: fonts.serif,
    fontSize: 34,
    lineHeight: 44,
    letterSpacing: -0.4,
    fontWeight: '600',
  },
  title: {
    fontFamily: fonts.serif,
    fontSize: 27,
    lineHeight: 36,
    letterSpacing: -0.2,
    fontWeight: '600',
  },
  heading: {
    fontFamily: fonts.serif,
    fontSize: 21,
    lineHeight: 29,
    fontWeight: '600',
  },
  subheading: {
    fontFamily: fonts.serif,
    fontSize: 17,
    lineHeight: 24,
    fontWeight: '600',
  },
  body: {
    fontSize: 15,
    lineHeight: 23,
  },
  bodyStrong: {
    fontSize: 15,
    lineHeight: 23,
    fontWeight: '600',
  },
  small: {
    fontSize: 13,
    lineHeight: 20,
  },
  micro: {
    fontSize: 11,
    lineHeight: 16,
    letterSpacing: 0.2,
  },
  label: {
    fontSize: 12,
    lineHeight: 16,
    fontWeight: '600',
    letterSpacing: 0.8,
    textTransform: 'uppercase',
  },
  mono: {
    fontFamily: fonts.mono,
    fontSize: 13,
    lineHeight: 20,
    fontVariant: ['tabular-nums'],
  },
  monoSmall: {
    fontFamily: fonts.mono,
    fontSize: 11,
    lineHeight: 17,
    fontVariant: ['tabular-nums'],
  },
  monoLarge: {
    fontFamily: fonts.mono,
    fontSize: 34,
    lineHeight: 42,
    fontWeight: '500',
    letterSpacing: -1,
    fontVariant: ['tabular-nums'],
  },
  number: {
    fontFamily: fonts.mono,
    fontSize: 17,
    lineHeight: 24,
    fontWeight: '600',
    fontVariant: ['tabular-nums'],
  },
});
