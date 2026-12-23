import type { PackFile, PackId, PackManifest } from '../types';

const VALID_PACKS: PackId[] = ['lite', 'standard', 'full'];

export async function fetchManifest(baseUrl: string): Promise<PackManifest> {
  const root = baseUrl.replace(/\/+$/, '');
  const url = `${root}/manifest.json`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(url, { signal: controller.signal, cache: 'no-store' });
    if (!response.ok) {
      throw new Error(`资源清单返回 HTTP ${response.status}`);
    }
    const raw = (await response.json()) as Partial<PackManifest>;
    if (!raw || typeof raw !== 'object' || !raw.packs) {
      throw new Error('资源清单格式不正确');
    }
    const packs: PackManifest['packs'] = {} as PackManifest['packs'];
    for (const id of VALID_PACKS) {
      const entry = raw.packs[id];
      if (!entry || !Array.isArray(entry.files)) {
        throw new Error(`资源清单缺少 ${id} 包`);
      }
      packs[id] = { files: entry.files.map((file) => normalizeFile(file, url)) };
    }
    return {
      version: String(raw.version || 'unknown'),
      generatedAt: raw.generatedAt,
      packs,
    };
  } finally {
    clearTimeout(timer);
  }
}

function normalizeFile(file: PackFile, manifestUrl: string): PackFile {
  if (!file || typeof file !== 'object') {
    throw new Error('资源清单中存在无效文件条目');
  }
  const id = String(file.id || '').trim();
  const path = String(file.path || id).trim();
  const bytes = Number(file.bytes);
  if (!id || !path || !Number.isFinite(bytes) || bytes <= 0) {
    throw new Error(`资源条目缺少 id / path / bytes：${id || '(空)'}`);
  }
  if (path.includes('..') || path.startsWith('/') || path.includes('\\')) {
    throw new Error(`资源路径不安全：${path}`);
  }
  const kind = ['core', 'model', 'skill', 'asset'].includes(file.kind) ? file.kind : 'asset';
  return {
    id,
    name: String(file.name || id),
    url: new URL(String(file.url || id), manifestUrl).toString(),
    bytes,
    path,
    kind: kind as PackFile['kind'],
    sha256: file.sha256 ? String(file.sha256) : undefined,
  };
}

export function manifestTotalBytes(manifest: PackManifest, packId: PackId): number {
  return manifest.packs[packId].files.reduce((sum, file) => sum + file.bytes, 0);
}
