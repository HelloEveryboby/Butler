import * as FileSystem from 'expo-file-system/legacy';
import { Platform } from 'react-native';
import type {
  ButlerConfig,
  DownloadItem,
  InstallLog,
  InstallSnapshot,
  PackId,
  PackManifest,
  ServiceRuntime,
} from '../types';
import { formatBytes } from '../lib/format';
import { extractZipInto } from './archive';
import { PackDownloader, workspaceRoot } from './downloader';
import { fetchManifest } from './manifest';
import { startService } from './coreService';

export interface InstallerHooks {
  onUpdate: (snapshot: InstallSnapshot) => void;
  onService: (service: ServiceRuntime) => void;
  onToken: (token?: string) => void;
}

export interface InstallerOptions {
  packId: PackId;
  manifestBaseUrl: string;
  config: ButlerConfig;
  token?: string;
  workspace?: string;
  initial?: InstallSnapshot | null;
  hooks: InstallerHooks;
}

const MAX_LOGS = 240;

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function makeSnapshot(packId: PackId): InstallSnapshot {
  const now = Date.now();
  return {
    packId,
    phase: 'preparing',
    items: [],
    logs: [],
    startedAt: now,
    updatedAt: now,
  };
}

export class Installer {
  private snapshot: InstallSnapshot;
  private readonly downloader = new PackDownloader();
  private readonly hooks: InstallerHooks;
  private readonly workspace: string;
  private readonly manifestBaseUrl: string;
  private readonly config: ButlerConfig;
  private token?: string;
  private pauseRequested = false;
  private cancelRequested = false;
  private running = false;
  private lastEmit = 0;

  constructor(options: InstallerOptions) {
    this.hooks = options.hooks;
    this.manifestBaseUrl = options.manifestBaseUrl;
    this.config = options.config;
    this.token = options.token;
    this.workspace = options.workspace || workspaceRoot();
    this.snapshot = options.initial
      ? clone(options.initial)
      : makeSnapshot(options.packId);
    this.snapshot.phase = this.normalizePhase(this.snapshot.phase);
    this.snapshot.updatedAt = Date.now();
    this.emit(true);
  }

  private normalizePhase(phase: InstallSnapshot['phase']): InstallSnapshot['phase'] {
    if (phase === 'preparing' || phase === 'idle') {
      return this.snapshot.items.length > 0 ? 'downloading' : 'preparing';
    }
    if (phase === 'cancelled') return 'cancelled';
    return phase;
  }

  get current(): InstallSnapshot {
    return this.snapshot;
  }

  private log(level: InstallLog['level'], text: string): void {
    this.snapshot.logs.push({ at: Date.now(), level, text });
    if (this.snapshot.logs.length > MAX_LOGS) {
      this.snapshot.logs = this.snapshot.logs.slice(-MAX_LOGS);
    }
    this.emit(true);
  }

  private emit(force = false): void {
    const now = Date.now();
    if (!force && now - this.lastEmit < 180) return;
    this.lastEmit = now;
    this.snapshot.updatedAt = now;
    this.hooks.onUpdate(clone(this.snapshot));
  }

  private setPhase(phase: InstallSnapshot['phase']): void {
    this.snapshot.phase = phase;
    this.emit(true);
  }

  private totalBytes(): number {
    return this.snapshot.items.reduce((sum, item) => sum + item.file.bytes, 0);
  }

  private completedBytes(): number {
    return this.snapshot.items.reduce((sum, item) => {
      if (item.status === 'done') return sum + item.file.bytes;
      return sum + Math.min(item.receivedBytes, item.file.bytes);
    }, 0);
  }

  private updateTotal(): void {
    const total = this.totalBytes();
    const completed = this.completedBytes();
    this.snapshot.totalBytes = total;
    this.snapshot.completedBytes = completed;
  }

  async run(): Promise<void> {
    if (this.running) return;
    this.running = true;
    this.cancelRequested = false;
    this.pauseRequested = false;

    try {
      if (Platform.OS !== 'web') {
        await FileSystem.makeDirectoryAsync(this.workspace, { intermediates: true });
      }

      if (this.snapshot.items.length === 0) {
        await this.prepareManifest();
      }
      if (this.cancelRequested) return;

      this.snapshot.pauseReason = undefined;
      const allDone = this.snapshot.items.every((item) => item.status === 'done');
      if (!allDone) {
        this.setPhase('downloading');
        await this.downloadAll();
      }
      if (this.pauseRequested) {
        this.snapshot.phase = 'paused';
        this.snapshot.pauseReason = '用户暂停';
        this.log('warn', '安装已暂停；继续时会从断点续传。');
        this.emit(true);
        return;
      }
      if (this.cancelRequested) return;
      if (this.snapshot.items.some((item) => item.status !== 'done')) return;

      this.setPhase('verifying');
      await this.verifyAll();
      if (this.cancelRequested) return;
      if (this.snapshot.items.some((item) => item.status !== 'done')) {
        throw new Error('有文件校验失败，请重试。');
      }

      await this.extractCore();
      if (this.cancelRequested) return;

      this.setPhase('starting');
      this.log('info', '正在启动本机内核，端口 127.0.0.1:8787…');
      const service = await startService({
        workspace: this.workspace,
        config: this.config,
        token: this.token,
      });
      this.hooks.onService(service);
      if (service.token) {
        this.token = service.token;
        this.hooks.onToken(service.token);
      }
      if (!service.running) {
        throw new Error(service.detail || '内核没有通过 /healthz 检查');
      }
      this.snapshot.serviceReady = true;
      this.snapshot.coreUrl = service.url;
      this.setPhase('done');
      this.snapshot.completedAt = Date.now();
      this.log('success', `内核已就绪：${service.url}`);
      this.emit(true);
    } catch (error) {
      this.snapshot.error = error instanceof Error ? error.message : String(error);
      this.snapshot.phase = 'failed';
      this.log('error', `安装失败：${this.snapshot.error}`);
      this.emit(true);
    } finally {
      this.running = false;
    }
  }

  private async prepareManifest(): Promise<void> {
    this.setPhase('preparing');
    this.log('info', `读取资源清单：${this.manifestBaseUrl}/manifest.json`);
    const manifest: PackManifest = await fetchManifest(this.manifestBaseUrl);
    const files = manifest.packs[this.snapshot.packId]?.files ?? [];
    if (files.length === 0) {
      throw new Error('资源清单里没有该资源包的文件');
    }
    this.snapshot.manifestVersion = manifest.version;
    this.snapshot.items = files.map<DownloadItem>((file) => ({
      file,
      status: 'pending',
      receivedBytes: 0,
    }));
    this.updateTotal();
    this.log('info', `资源包 ${this.snapshot.packId} 共 ${files.length} 个文件，合计 ${formatBytes(this.totalBytes())}。`);
    this.emit(true);
  }

  private async downloadAll(): Promise<void> {
    this.log('info', '开始下载资源；支持暂停、继续与断点续传。');
    for (const item of this.snapshot.items) {
      if (this.cancelRequested || this.pauseRequested) break;
      if (item.status === 'done') continue;

      if (await this.downloader.isFileComplete(item.file, this.workspace)) {
        item.status = 'done';
        item.receivedBytes = item.file.bytes;
        this.log('success', `已存在，跳过：${item.file.name}`);
        this.updateTotal();
        this.emit(true);
        continue;
      }

      item.status = 'downloading';
      item.error = undefined;
      this.log('info', `下载 ${item.file.name}（${formatBytes(item.file.bytes)}）`);
      this.emit(true);

      try {
        const outcome = await this.downloader.download(
          item.file,
          this.workspace,
          item.resumeData,
          (progress) => {
            item.receivedBytes = Math.min(progress.receivedBytes, item.file.bytes);
            this.updateTotal();
            this.emit();
          },
        );

        if (outcome === 'cancelled') {
          this.cancelRequested = true;
          return;
        }
        if (outcome === 'paused') {
          item.status = 'paused';
          item.resumeData = await this.downloader.pause();
          this.pauseRequested = true;
          this.snapshot.phase = 'paused';
          this.snapshot.pauseReason = '用户暂停';
          this.log('warn', `已暂停：${item.file.name}`);
          this.emit(true);
          return;
        }

        if (item.file.kind === 'core' && item.file.path.endsWith('.zip')) {
          item.status = 'done';
          item.receivedBytes = item.file.bytes;
          this.log('success', `下载完成：${item.file.name}（待解压）`);
        } else {
          await this.downloader.promoteFile(item.file, this.workspace);
          item.status = 'done';
          item.receivedBytes = item.file.bytes;
          this.log('success', `已落盘：${item.file.path}`);
        }
      } catch (error) {
        item.status = 'failed';
        item.error = error instanceof Error ? error.message : String(error);
        throw new Error(`${item.file.name} 下载失败：${item.error}`);
      }
      this.updateTotal();
      this.emit(true);
    }
  }

  private async verifyAll(): Promise<void> {
    this.log('info', '校验已下载文件的大小…');
    for (const item of this.snapshot.items) {
      if (item.status !== 'done') continue;
      if (Platform.OS === 'web') {
        if (item.receivedBytes !== item.file.bytes) {
          item.status = 'failed';
          item.error = '字节数与清单不一致';
        }
        continue;
      }
      let uri: string;
      if (item.file.kind === 'core' && item.file.path.endsWith('.zip')) {
        uri = this.downloader.partialUri(item.file, this.workspace);
      } else {
        uri = `${this.workspace.replace(/\/+$/, '')}/${item.file.path}`;
      }
      const info = await FileSystem.getInfoAsync(uri);
      const size = info.exists && !info.isDirectory ? (info.size ?? -1) : -1;
      if (size !== item.file.bytes) {
        item.status = 'failed';
        item.error = `期望 ${item.file.bytes} B，实际 ${size} B`;
      }
    }
    const failed = this.snapshot.items.filter((item) => item.status === 'failed');
    if (failed.length > 0) {
      this.log('error', `${failed.length} 个文件校验失败。`);
    } else {
      this.log('success', '全部文件校验通过。');
    }
    this.emit(true);
  }

  private async extractCore(): Promise<void> {
    const archives = this.snapshot.items.filter(
      (item) => item.file.kind === 'core' && item.file.path.endsWith('.zip'),
    );
    if (archives.length === 0) {
      this.log('warn', '资源包里没有 core.zip，跳过内核解压。');
      return;
    }
    if (Platform.OS === 'web') {
      this.log('warn', 'Web 预览不执行本地解压；Android dev build 会解压内核。');
      return;
    }
    this.setPhase('extracting');
    for (const item of archives) {
      const uri = this.downloader.partialUri(item.file, this.workspace);
      this.log('info', `解压内核：${item.file.name}`);
      const count = await extractZipInto(uri, this.workspace);
      await FileSystem.deleteAsync(uri, { idempotent: true });
      this.log('success', `内核已解压（${count} 个条目）。`);
    }
    const marker = {
      packId: this.snapshot.packId,
      manifestVersion: this.snapshot.manifestVersion,
      installedAt: Date.now(),
      workspace: this.workspace,
    };
    await FileSystem.writeAsStringAsync(
      `${this.workspace.replace(/\/+$/, '')}/install.json`,
      JSON.stringify(marker, null, 2),
    );
  }

  async pause(): Promise<void> {
    this.pauseRequested = true;
    const resumeData = await this.downloader.pause();
    if (resumeData) {
      const currentId = this.downloader.currentFileId;
      const item = this.snapshot.items.find((entry) => entry.file.id === currentId);
      if (item) item.resumeData = resumeData;
    }
    if (!this.running) {
      this.snapshot.phase = 'paused';
      this.snapshot.pauseReason = '用户暂停';
      this.log('warn', '安装已暂停；继续时会从断点续传。');
      this.emit(true);
    }
  }

  async cancel(): Promise<void> {
    this.cancelRequested = true;
    await this.downloader.cancel();
    await this.downloader.cleanup(this.workspace);
    this.snapshot.phase = 'cancelled';
    this.snapshot.items = [];
    this.snapshot.totalBytes = 0;
    this.snapshot.completedBytes = 0;
    this.log('warn', '安装已取消，临时文件已清理。');
    this.emit(true);
  }

}
