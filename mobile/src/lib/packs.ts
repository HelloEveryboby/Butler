import type { PackId, PackMeta } from '../types';

export const PACKS: PackMeta[] = [
  {
    id: 'lite',
    name: '轻量',
    tagline: '先把管家跑起来',
    sizeLabel: '480 MB',
    bytes: 480 * 1024 * 1024,
    contents: ['Python 内核与运行依赖', '基础技能（计算、笔记、文件）', '轻量对话模型'],
  },
  {
    id: 'standard',
    name: '标准',
    tagline: '日常够用的一套',
    sizeLabel: '1.2 GB',
    bytes: 1.2 * 1024 * 1024 * 1024,
    recommended: true,
    contents: ['轻量的全部内容', '中文语音与文档处理', '标准对话模型与示例数据'],
  },
  {
    id: 'full',
    name: '完整',
    tagline: '把本地能力装满',
    sizeLabel: '2.8 GB',
    bytes: 2.8 * 1024 * 1024 * 1024,
    contents: ['标准的全部内容', '视觉 / OCR 与完整技能', '完整模型与离线示例'],
  },
];

export function packById(id: PackId): PackMeta {
  return PACKS.find((pack) => pack.id === id) ?? PACKS[1];
}

export function defaultPackBaseUrl(): string {
  return process.env.EXPO_PUBLIC_PACK_BASE_URL || 'http://10.0.2.2:8788';
}

export function defaultCoreUrl(): string {
  return process.env.EXPO_PUBLIC_CORE_URL || 'http://127.0.0.1:8787';
}

export function envToken(): string | undefined {
  return process.env.EXPO_PUBLIC_BUTLER_TOKEN || undefined;
}
