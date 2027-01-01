import { NativeModules, Platform } from 'react-native';
import { defaultCoreUrl, envToken } from '../lib/packs';
import { KEYS, secure } from '../lib/storage';
import type { ButlerConfig, CoreHealth, ServiceRuntime } from '../types';

interface NativeStartResult {
  token: string;
  url: string;
  workspace: string;
}

interface NativeCoreModule {
  startCore(options: Record<string, unknown>): Promise<NativeStartResult>;
  stopCore(): Promise<void>;
  getToken(): Promise<string | null>;
  getWorkspace(): Promise<string>;
}

const nativeCore = NativeModules.ButlerCore as NativeCoreModule | undefined;

async function fetchHealth(url: string, timeoutMs = 1500): Promise<CoreHealth | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${url}/healthz`, {
      signal: controller.signal,
      cache: 'no-store',
    });
    if (!response.ok) return null;
    return (await response.json()) as CoreHealth;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

export async function pingCore(url = defaultCoreUrl()): Promise<CoreHealth | null> {
  return fetchHealth(url);
}

export async function waitForCore(
  url = defaultCoreUrl(),
  timeoutMs = 45000,
  onTick?: (waitedMs: number) => void,
): Promise<boolean> {
  const startedAt = Date.now();
  while (Date.now() - startedAt < timeoutMs) {
    const health = await fetchHealth(url, 1200);
    if (health?.status === 'ok') return true;
    onTick?.(Date.now() - startedAt);
    await new Promise((resolve) => setTimeout(resolve, 700));
  }
  return false;
}

export async function resolveToken(): Promise<string | undefined> {
  const fromEnv = envToken();
  if (fromEnv) return fromEnv;
  if (nativeCore?.getToken) {
    try {
      const token = await nativeCore.getToken();
      if (token) {
        await secure.set(KEYS.token, token);
        return token;
      }
    } catch {
      // 继续尝试本地缓存
    }
  }
  return (await secure.get(KEYS.token)) ?? undefined;
}

export interface StartServiceOptions {
  workspace: string;
  config: ButlerConfig;
  token?: string;
  restart?: boolean;
  /** 已安装运行时 bin 目录，注入内核进程 PATH */
  runtimePath?: string;
}

export async function startService(options: StartServiceOptions): Promise<ServiceRuntime> {
  const url = defaultCoreUrl();
  const existing = await fetchHealth(url, 900);

  if (existing?.status === 'ok' && !options.restart) {
    const token = options.token ?? (await resolveToken());
    return {
      running: true,
      url,
      token,
      workspace: options.workspace,
      embedded: false,
      detail: '已连接到本机正在运行的内核。',
    };
  }

  if (existing?.status === 'ok' && options.restart && Platform.OS !== 'android') {
    const token = options.token ?? (await resolveToken());
    return {
      running: true,
      url,
      token,
      workspace: options.workspace,
      embedded: false,
      detail: 'Web / 开发预览无法重启外部内核，已保持当前连接。',
    };
  }

  if (existing?.status === 'ok' && options.restart) {
    await stopService();
    for (let attempt = 0; attempt < 20; attempt += 1) {
      if (!(await fetchHealth(url, 500))) break;
      await new Promise((resolve) => setTimeout(resolve, 300));
    }
  }

  if (Platform.OS === 'android' && nativeCore?.startCore) {
    try {
      const result = await nativeCore.startCore({
        workspace: options.workspace,
        port: 8787,
        token: options.token,
        provider:
          options.config.modelSource === 'local' ? 'ollama' : options.config.modelSource,
        model: options.config.model,
        baseUrl: options.config.baseUrl,
        localFirst: options.config.privacy.localFirst,
        runtimePath: options.runtimePath ?? '',
      });
      const ready = await waitForCore(result.url || url, 60000);
      if (!ready) {
        return {
          running: false,
          url: result.url || url,
          token: result.token,
          workspace: result.workspace,
          embedded: true,
          detail: '内核进程已启动，但 60 秒内没有通过 /healthz 检查。',
        };
      }
      if (result.token) await secure.set(KEYS.token, result.token);
      return {
        running: true,
        url: result.url || url,
        token: result.token,
        workspace: result.workspace,
        embedded: true,
      };
    } catch (error) {
      return {
        running: false,
        url,
        embedded: true,
        detail: error instanceof Error ? error.message : String(error),
      };
    }
  }

  const health = await fetchHealth(url, 2000);
  const token = options.token ?? (await resolveToken());
  if (health?.status === 'ok') {
    return {
      running: true,
      url,
      token,
      workspace: options.workspace,
      embedded: false,
      detail: '已连接到本机正在运行的内核。',
    };
  }
  return {
    running: false,
    url,
    token,
    workspace: options.workspace,
    embedded: false,
    detail:
      Platform.OS === 'web'
        ? 'Web 预览不会启动内嵌 Python；请先在终端运行本机内核。'
        : '未检测到本机内核，且当前构建没有可用的 Chaquopy 桥接。',
  };
}

export async function stopService(): Promise<void> {
  if (nativeCore?.stopCore) {
    try {
      await nativeCore.stopCore();
    } catch {
      // ignore
    }
  }
}

export async function nativeWorkspace(): Promise<string | null> {
  if (!nativeCore?.getWorkspace) return null;
  try {
    return await nativeCore.getWorkspace();
  } catch {
    return null;
  }
}
