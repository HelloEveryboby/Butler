import { fromByteArray, toByteArray } from 'base64-js';
import * as Device from 'expo-device';
import * as FileSystem from 'expo-file-system/legacy';
import { Platform } from 'react-native';
import { extractZipEntries, guessBinDir } from '../lib/runtime-archive';
import { PackDownloader, workspaceRoot, type DownloadProgress } from './downloader';

export type RuntimeProvision = 'embedded' | 'download' | 'unsupported';

export interface RuntimeTarget {
  abi: string;
  url: string;
  bytes: number;
  /** 系统自带能力，可直接校验 */
  md5?: string;
  /** 记录用；接入哈希库后再做二次校验 */
  sha256?: string;
  stripComponents?: number;
  /** 压缩包内的 bin 目录，用于拼 PATH */
  binDir?: string;
}

export interface RuntimeEntry {
  id: string;
  name: string;
  version?: string;
  kind: 'interpreter' | 'toolchain' | 'engine';
  provision: RuntimeProvision;
  /** 缺失时是否必须提示用户 */
  required?: boolean;
  note?: string;
  targets?: Record<string, RuntimeTarget>;
}

export interface RuntimeManifest {
  version: string;
  generatedAt?: string;
  runtimes: RuntimeEntry[];
}

export interface InstalledRuntime {
  id: string;
  name: string;
  version?: string;
  abi: string;
  bytes: number;
  installedAt: number;
  binDir?: string;
}

export type RuntimeStatus = 'embedded' | 'installed' | 'available' | 'no-build' | 'unsupported';

export interface RuntimeState {
  entry: RuntimeEntry;
  target?: RuntimeTarget;
  installed?: InstalledRuntime;
  status: RuntimeStatus;
  reason?: string;
}

const RUNTIME_DIR = 'runtimes';
const INDEX_FILE = 'index.json';

export function runtimeSourceUrl(): string {
  return (process.env.EXPO_PUBLIC_RUNTIME_BASE_URL || '').replace(/\/+$/, '');
}

export function runtimeAbi(): string {
  if (Platform.OS === 'web') return 'web';
  const abis = Device.supportedCpuArchitectures ?? [];
  for (const candidate of ['arm64-v8a', 'x86_64', 'armeabi-v7a', 'x86']) {
    if (abis.includes(candidate)) return candidate;
  }
  return abis[0] ?? 'unknown';
}

function runtimeRoot(workspace: string): string {
  return `${workspace.replace(/\/+$/, '')}/${RUNTIME_DIR}`;
}

export function runtimeInstallDir(workspace: string, id: string): string {
  return `${runtimeRoot(workspace)}/${id}`;
}

export async function readRuntimeIndex(workspace: string): Promise<InstalledRuntime[]> {
  const file = `${runtimeRoot(workspace)}/${INDEX_FILE}`;
  try {
    const info = await FileSystem.getInfoAsync(file);
    if (!info.exists) return [];
    const raw = await FileSystem.readAsStringAsync(file);
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as InstalledRuntime[]) : [];
  } catch {
    return [];
  }
}

async function writeRuntimeIndex(workspace: string, items: InstalledRuntime[]): Promise<void> {
  const dir = runtimeRoot(workspace);
  await FileSystem.makeDirectoryAsync(dir, { intermediates: true });
  await FileSystem.writeAsStringAsync(`${dir}/${INDEX_FILE}`, JSON.stringify(items, null, 2));
}

export async function fetchRuntimeManifest(): Promise<RuntimeManifest> {
  const base = runtimeSourceUrl();
  if (!base) throw new Error('还没有配置运行时源（EXPO_PUBLIC_RUNTIME_BASE_URL）。');
  const response = await fetch(`${base}/runtimes.json`, { cache: 'no-store' });
  if (!response.ok) throw new Error(`运行时清单返回 HTTP ${response.status}`);
  const raw: unknown = await response.json();
  const manifest = raw as Partial<RuntimeManifest>;
  if (!manifest || !Array.isArray(manifest.runtimes)) {
    throw new Error('运行时清单格式不正确');
  }
  return { version: String(manifest.version ?? 'unknown'), generatedAt: manifest.generatedAt, runtimes: manifest.runtimes };
}

export function describeRuntimes(
  manifest: RuntimeManifest,
  installed: InstalledRuntime[],
  abi = runtimeAbi(),
): RuntimeState[] {
  const byId = new Map(installed.map((item) => [item.id, item]));
  return manifest.runtimes.map((entry) => {
    const installedItem = byId.get(entry.id);
    if (entry.provision === 'embedded') {
      return { entry, status: 'embedded', reason: '随应用内置，无需下载' };
    }
    if (entry.provision === 'unsupported') {
      return { entry, status: 'unsupported', reason: entry.note || '当前平台不支持' };
    }
    const target = entry.targets?.[abi];
    if (installedItem) return { entry, target, installed: installedItem, status: 'installed' };
    if (!target) {
      return { entry, status: 'no-build', reason: `没有 ${abi} 的构建包` };
    }
    return { entry, target, status: 'available' };
  });
}

export function missingRequired(states: RuntimeState[]): RuntimeState[] {
  return states.filter(
    (state) => state.entry.required && state.status !== 'embedded' && state.status !== 'installed',
  );
}

async function verifyDownload(uri: string, target: RuntimeTarget): Promise<void> {
  if (!target.md5) return;
  const info = await FileSystem.getInfoAsync(uri, { md5: true });
  const actual = info.exists ? info.md5 : undefined;
  if (!actual) throw new Error('无法读取下载文件的校验值，已中止安装。');
  if (actual.toLowerCase() !== target.md5.toLowerCase()) {
    throw new Error('校验失败：下载内容与清单不一致，请重试。');
  }
}

export async function installRuntime(
  entry: RuntimeEntry,
  workspace: string,
  onProgress?: (progress: DownloadProgress) => void,
): Promise<InstalledRuntime> {
  if (Platform.OS === 'web') throw new Error('Web 预览不能安装运行时，请在手机上操作。');
  const abi = runtimeAbi();
  const target = entry.targets?.[abi];
  if (!target) throw new Error(`${entry.name} 没有适配 ${abi} 的安装包。`);

  const downloader = new PackDownloader();
  const outcome = await downloader.download(
    {
      id: `runtime-${entry.id}`,
      name: entry.name,
      url: target.url,
      bytes: target.bytes,
      path: '',
      kind: 'asset',
    },
    workspace,
    undefined,
    onProgress,
  );
  if (outcome !== 'done') throw new Error('下载已取消。');

  const partial = `${workspace.replace(/\/+$/, '')}/.downloads/runtime-${entry.id}.part`;
  await verifyDownload(partial, target);

  const base64 = await FileSystem.readAsStringAsync(partial, {
    encoding: FileSystem.EncodingType.Base64,
  });
  const files = extractZipEntries(toByteArray(base64), target.stripComponents ?? 0);
  if (!files.length) throw new Error('压缩包是空的，或路径全部被安全检查拒绝。');

  const installDir = runtimeInstallDir(workspace, entry.id);
  await FileSystem.deleteAsync(installDir, { idempotent: true });
  for (const file of files) {
    const target_uri = `${installDir}/${file.path}`;
    const parent = target_uri.slice(0, target_uri.lastIndexOf('/'));
    await FileSystem.makeDirectoryAsync(parent, { intermediates: true });
    await FileSystem.writeAsStringAsync(target_uri, fromByteArray(file.data), {
      encoding: FileSystem.EncodingType.Base64,
    });
  }

  const record: InstalledRuntime = {
    id: entry.id,
    name: entry.name,
    version: entry.version,
    abi,
    bytes: target.bytes,
    installedAt: Date.now(),
    binDir: guessBinDir(
      files.map((file) => file.path),
      target.binDir,
    ) ?? undefined,
  };
  const index = await readRuntimeIndex(workspace);
  await writeRuntimeIndex(workspace, [...index.filter((item) => item.id !== entry.id), record]);
  await FileSystem.deleteAsync(partial, { idempotent: true });
  return record;
}

export async function removeRuntime(workspace: string, id: string): Promise<void> {
  await FileSystem.deleteAsync(runtimeInstallDir(workspace, id), { idempotent: true });
  const index = await readRuntimeIndex(workspace);
  await writeRuntimeIndex(
    workspace,
    index.filter((item) => item.id !== id),
  );
}

/** 拼出要注入内核进程的 PATH 前缀；没有已安装运行时返回空字符串。 */
export async function runtimeSearchPath(workspace: string): Promise<string> {
  const index = await readRuntimeIndex(workspace);
  const dirs: string[] = [];
  for (const item of index) {
    if (!item.binDir) continue;
    const base = runtimeInstallDir(workspace, item.id).replace(/\/+$/, '');
    const bin = item.binDir.replace(/^\/+/, '');
    dirs.push(`${base}/${bin}`);
  }
  return dirs.join(Platform.OS === 'windows' ? ';' : ':');
}

export function defaultWorkspace(): string {
  return workspaceRoot();
}
