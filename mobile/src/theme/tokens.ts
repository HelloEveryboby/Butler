import { Platform } from 'react-native';

/**
 * 设计令牌 —— 与 prototypes/butler-mobile/assets/styles.css 一一对应。
 * 页面只能引用这里的值，不要写一次性颜色 / 字号。
 */
export const colors = {
  paper: '#faf8f4',
  paper2: '#fffdf9',
  paper3: '#f3efe7',
  ink: '#1d1c1a',
  inkSoft: '#4a4741',
  muted: '#7c776e',
  line: '#e7e1d6',
  lineStrong: '#d6cfc1',
  accent: '#2f5d50',
  accentDeep: '#24473d',
  accentSoft: '#e8f0ec',
  ok: '#3c6b4f',
  okSoft: '#e9f1ea',
  warn: '#a76a35',
  warnSoft: '#fbf0e3',
  bad: '#a23f34',
  badSoft: '#fbeae7',
  white: '#ffffff',
  scrim: 'rgba(24, 22, 20, 0.42)',
} as const;

export const radius = { sm: 10, md: 14, lg: 18, pill: 999 } as const;

/** 4 的倍数 */
export const space = (n: number): number => n * 4;

export const font = {
  body: Platform.select({ ios: 'PingFang SC', android: 'sans-serif', default: 'System' }),
  serif: Platform.select({ ios: 'Songti SC', android: 'serif', default: 'serif' }),
  mono: Platform.select({ ios: 'Menlo', android: 'monospace', default: 'monospace' }),
} as const;

export const fontSize = {
  micro: 10.5,
  small: 12,
  body: 14,
  title: 20,
  display: 27,
  huge: 34,
} as const;

export const shadow = {
  card: {
    shadowColor: '#1d1c1a',
    shadowOpacity: 0.05,
    shadowRadius: 6,
    shadowOffset: { width: 0, height: 2 },
    elevation: 1,
  },
  float: {
    shadowColor: '#1d1c1a',
    shadowOpacity: 0.14,
    shadowRadius: 18,
    shadowOffset: { width: 0, height: 10 },
    elevation: 6,
  },
} as const;
