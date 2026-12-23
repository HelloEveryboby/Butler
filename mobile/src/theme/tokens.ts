import { Platform } from 'react-native';

export const colors = {
  paper: '#faf8f4',
  surface: '#ffffff',
  surfaceAlt: '#f2eee6',
  surfaceSunken: '#ece7dd',
  ink: '#1d1c1a',
  inkSoft: '#575249',
  muted: '#8b857a',
  faint: '#b4ad9f',
  line: '#e4ded3',
  lineStrong: '#d2cabc',
  accent: '#2f5d50',
  accentInk: '#24483e',
  accentSoft: '#e6efe9',
  accentLine: '#b9cdc3',
  success: '#2f6b4f',
  successSoft: '#e7f0ea',
  warn: '#95651c',
  warnSoft: '#f7eedc',
  danger: '#a8453c',
  dangerSoft: '#f6e7e4',
  info: '#3e5f74',
  infoSoft: '#e8eef2',
  overlay: 'rgba(29, 28, 26, 0.42)',
} as const;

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

export const radius = {
  sm: 8,
  md: 10,
  lg: 14,
  xl: 20,
  pill: 999,
} as const;

export const fonts = {
  serif: 'ButlerSerif',
  sans: Platform.select({
    android: 'sans-serif',
    ios: 'System',
    default:
      '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Noto Sans SC", sans-serif',
  }),
  mono: Platform.select({
    android: 'monospace',
    ios: 'Menlo',
    default: '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace',
  }),
} as const;

export const layout = {
  maxWidth: 560,
  gutter: 20,
  tabBarHeight: 62,
} as const;
