import { unzipSync } from 'fflate';

export interface ExtractedFile {
  /** 相对运行时根目录的安全路径 */
  path: string;
  data: Uint8Array;
}

/**
 * 把压缩包内的条目名转成安全相对路径。
 * 拒绝绝对路径、`..` 穿越与 Windows 盘符，并剥掉 manifest 指定的顶层目录。
 */
export function safeEntryPath(name: string, stripComponents = 0): string | null {
  const normalized = name.replace(/\\/g, '/').replace(/^\/+/, '');
  if (!normalized || normalized.endsWith('/')) return null;
  if (normalized.includes('..')) return null;
  if (/^[a-zA-Z]:/.test(normalized)) return null;
  if (normalized.startsWith('__MACOSX/')) return null;

  const parts = normalized.split('/').filter(Boolean);
  if (stripComponents > 0) {
    if (parts.length <= stripComponents) return null;
    parts.splice(0, stripComponents);
  }
  if (!parts.length) return null;
  return parts.join('/');
}

/** 解压 zip 到内存条目列表；路径已做安全处理 */
export function extractZipEntries(bytes: Uint8Array, stripComponents = 0): ExtractedFile[] {
  const entries = unzipSync(bytes);
  const files: ExtractedFile[] = [];
  for (const [name, data] of Object.entries(entries)) {
    const path = safeEntryPath(name, stripComponents);
    if (!path) continue;
    files.push({ path, data });
  }
  return files;
}

/**
 * 可执行文件的常见落点：优先 bin 目录，其次根目录下的同名文件。
 * 返回值用于登记到 PATH，不保证平台允许执行。
 */
export function guessBinDir(paths: string[], binHint?: string): string | null {
  if (binHint && paths.some((path) => path.startsWith(`${binHint}/`))) return binHint;
  const bins = paths.filter((path) => /(^|\/)bin\/[^/]+$/.test(path));
  if (!bins.length) return null;
  const first = bins[0];
  return first.slice(0, first.lastIndexOf('/'));
}
