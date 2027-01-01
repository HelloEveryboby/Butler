import { Platform } from 'react-native';

/**
 * 取值依据：apple-design › references/tokens.md（HIG 语义色与 Dynamic Type 默认字号）。
 * 正文对比度按 4.5:1 下限选取，所以二级文字用 73% 的黑，而不是更浅的 systemGray。
 */
export const colors = {
  // 背景层级：systemGroupedBackground / secondarySystemGroupedBackground
  paper: '#f2f2f7',
  surface: '#ffffff',
  surfaceAlt: 'rgba(120, 120, 128, 0.12)',
  surfaceSunken: '#e5e5ea',

  // 文字：label / secondaryLabel
  ink: '#000000',
  inkSoft: 'rgba(60, 60, 67, 0.73)',
  muted: 'rgba(60, 60, 67, 0.73)',
  // 与 muted 同值，避免用 3.5:1 的浅灰做正文；层级交给字号与字重
  faint: 'rgba(60, 60, 67, 0.73)',
  // 仅装饰：tertiaryLabel，不可承载文字
  chevron: 'rgba(60, 60, 67, 0.3)',

  // 分隔线：separator
  line: 'rgba(60, 60, 67, 0.29)',
  lineStrong: 'rgba(60, 60, 67, 0.36)',

  // 交互色：systemBlue。白字按钮用 accentFill（4.5:1），蓝字用 accentInk
  accent: '#007aff',
  accentFill: '#0071ec',
  accentInk: '#0062ce',
  accentSoft: 'rgba(0, 122, 255, 0.12)',
  accentLine: 'rgba(0, 122, 255, 0.24)',

  // 状态色，正文取值来自 HIG 提高对比度档位
  success: '#008932',
  successSoft: 'rgba(52, 199, 89, 0.16)',
  warn: '#c55300',
  warnSoft: 'rgba(255, 149, 0, 0.16)',
  danger: '#e9152d',
  dangerFill: '#de332a',
  dangerSoft: 'rgba(255, 59, 48, 0.12)',
  info: '#008198',
  infoSoft: 'rgba(0, 195, 208, 0.14)',

  overlay: 'rgba(0, 0, 0, 0.4)',
} as const;

/** HIG 默认字号阶梯：size / lineHeight / weight / letterSpacing */
export const type = {
  largeTitle: { fontSize: 34, lineHeight: 41, fontWeight: '700', letterSpacing: -0.68 },
  title1: { fontSize: 28, lineHeight: 34, fontWeight: '700', letterSpacing: -0.56 },
  title2: { fontSize: 22, lineHeight: 28, fontWeight: '600', letterSpacing: -0.33 },
  title3: { fontSize: 20, lineHeight: 25, fontWeight: '600', letterSpacing: -0.2 },
  headline: { fontSize: 17, lineHeight: 22, fontWeight: '600', letterSpacing: -0.24 },
  body: { fontSize: 17, lineHeight: 22, letterSpacing: -0.24 },
  callout: { fontSize: 16, lineHeight: 21, letterSpacing: -0.2 },
  subhead: { fontSize: 15, lineHeight: 20, letterSpacing: -0.16 },
  footnote: { fontSize: 13, lineHeight: 18, letterSpacing: -0.08 },
  caption1: { fontSize: 12, lineHeight: 16, letterSpacing: 0 },
  caption2: { fontSize: 11, lineHeight: 13, letterSpacing: 0.07 },
} as const;

/** 触控区：iOS 默认 44×44pt */
export const touchTarget = 44;

export const space = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 20,
  '2xl': 24,
  '3xl': 32,
  '4xl': 40,
  '5xl': 56,
} as const;

/** 圆角：控制件 10，卡片 14，弹层 22，药丸全圆 */
export const radius = {
  sm: 8,
  md: 10,
  lg: 14,
  xl: 22,
  pill: 999,
} as const;

export const fonts = {
  sans: Platform.select({
    android: 'sans-serif',
    ios: 'System',
    default:
      '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "PingFang SC", "Noto Sans SC", sans-serif',
  }),
  mono: Platform.select({
    android: 'monospace',
    ios: 'Menlo',
    default: '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace',
  }),
} as const;

export const layout = {
  maxWidth: 560,
  gutter: 16,
  tabBarHeight: 49,
} as const;
