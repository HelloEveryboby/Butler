import * as FileSystem from 'expo-file-system/legacy';
import { Platform } from 'react-native';
import type { DownloadItem, PackFile } from '../types';

export type DownloadOutcome = 'done' | 'paused' | 'cancelled';

export interface DownloadProgress {
  receivedBytes: number;
  totalBytes: number;
}

type ProgressHandler = (progress: DownloadProgress) => void;

const webBuffers = new Map<string, Uint8Array[]>();
const webReceived = new Map<string, number>();

function safeName(value: string): string {
  return value.replace(/[^a-zA-Z0-9._-]/g, '_');
}

function joinPath(root: string, ...parts: string[]): string {
  return `${root.replace(/\/+$/, '')}/${parts.map((part) => part.replace(/^\/+/, '')).join('/')}`;
}

async function ensureDir(uri: string): Promise<void> {
  await FileSystem.makeDirectoryAsync(uri, { intermediates: true });
}

async function fileSize(uri: string): Promise<number | null> {
  try {
    const info = await FileSystem.getInfoAsync(uri);
    if (!info.exists || info.isDirectory) return null;
    return info.size ?? null;
  } catch {
    return null;
  }
}

export function workspaceRoot(): string {
  if (Platform.OS === 'web') return 'web://butler';
  return joinPath(FileSystem.documentDirectory ?? 'file:///data/user/0/com.butler.mobile/files/', 'butler');
}

export class PackDownloader {
  private nativeTask: FileSystem.DownloadResumable | null = null;
  private webAbort: AbortController | null = null;
  private pauseRequested = false;
  private cancelRequested = false;
  private activeFileId: string | null = null;
  private activeResumeData?: string;

  get busy(): boolean {
    return Boolean(this.nativeTask || this.webAbort);
  }

  async download(
    file: PackFile,
    workspace: string,
    knownResumeData?: string,
    onProgress?: ProgressHandler,
  ): Promise<DownloadOutcome> {
    this.pauseRequested = false;
    this.cancelRequested = false;
    this.activeFileId = file.id;
    this.activeResumeData = knownResumeData;

    if (Platform.OS === 'web') {
      return this.downloadWeb(file, onProgress);
    }
    return this.downloadNative(file, workspace, knownResumeData, onProgress);
  }

  private async downloadNative(
    file: PackFile,
    workspace: string,
    knownResumeData: string | undefined,
    onProgress?: ProgressHandler,
  ): Promise<DownloadOutcome> {
    const downloadsDir = joinPath(workspace, '.downloads');
    await ensureDir(downloadsDir);
    const partialUri = joinPath(downloadsDir, `${safeName(file.id)}.part`);

    const existingPartial = await fileSize(partialUri);
    if (!knownResumeData && existingPartial && existingPartial > 0) {
      // Expo 的原生续传依赖 resumeData；没有它就只能重新下载，避免写出损坏文件。
      await FileSystem.deleteAsync(partialUri, { idempotent: true });
    }

    const task = FileSystem.createDownloadResumable(
      file.url,
      partialUri,
      {},
      (event) => {
        onProgress?.({
          receivedBytes: Math.max(0, event.totalBytesWritten),
          totalBytes: file.bytes,
        });
      },
      knownResumeData,
    );
    this.nativeTask = task;

    try {
      let result: Awaited<ReturnType<typeof task.downloadAsync>>;
      try {
        result = await task.downloadAsync();
      } catch (error) {
        if (this.cancelRequested) {
          await FileSystem.deleteAsync(partialUri, { idempotent: true });
          return 'cancelled';
        }
        if (this.pauseRequested) {
          return 'paused';
        }
        throw error;
      }
      if (this.cancelRequested) {
        await FileSystem.deleteAsync(partialUri, { idempotent: true });
        return 'cancelled';
      }
      if (this.pauseRequested || !result) {
        return 'paused';
      }
      if (result.status < 200 || result.status >= 300) {
        throw new Error(`下载返回 HTTP ${result.status}`);
      }
      const downloaded = await fileSize(partialUri);
      if (downloaded !== null && Math.abs(downloaded - file.bytes) > 0) {
        throw new Error(`文件大小不符：期望 ${file.bytes} B，实际 ${downloaded} B`);
      }
      onProgress?.({ receivedBytes: file.bytes, totalBytes: file.bytes });
      return 'done';
    } finally {
      this.nativeTask = null;
      this.activeFileId = null;
    }
  }

  private async downloadWeb(
    file: PackFile,
    onProgress?: ProgressHandler,
  ): Promise<DownloadOutcome> {
    const previous = webBuffers.get(file.id);
    let received = previous ? (webReceived.get(file.id) ?? 0) : 0;
    if (!previous && (webReceived.get(file.id) ?? 0) > 0) {
      webReceived.set(file.id, 0);
      received = 0;
    }
    const chunks: Uint8Array[] = previous ?? [];
    const controller = new AbortController();
    this.webAbort = controller;

    try {
      const response = await fetch(file.url, {
        signal: controller.signal,
        headers: received > 0 ? { Range: `bytes=${received}-` } : undefined,
        cache: 'no-store',
      });
      if (!response.ok && response.status !== 206) {
        throw new Error(`下载返回 HTTP ${response.status}`);
      }
      const isResume = response.status === 206;
      if (!isResume && received > 0) {
        chunks.length = 0;
        received = 0;
      }
      const reader = response.body?.getReader();
      if (!reader) {
        const buffer = new Uint8Array(await response.arrayBuffer());
        chunks.push(buffer);
        received += buffer.byteLength;
      } else {
        for (;;) {
          if (this.cancelRequested || this.pauseRequested) {
            controller.abort();
            break;
          }
          const { done, value } = await reader.read();
          if (done) break;
          if (value) {
            chunks.push(value);
            received += value.byteLength;
            webBuffers.set(file.id, chunks);
            webReceived.set(file.id, received);
            onProgress?.({ receivedBytes: received, totalBytes: file.bytes });
          }
        }
      }

      if (this.cancelRequested) {
        webBuffers.delete(file.id);
        webReceived.delete(file.id);
        return 'cancelled';
      }
      if (this.pauseRequested) {
        webBuffers.set(file.id, chunks);
        webReceived.set(file.id, received);
        return 'paused';
      }
      if (received !== file.bytes) {
        throw new Error(`文件大小不符：期望 ${file.bytes} B，实际 ${received} B`);
      }
      webBuffers.delete(file.id);
      webReceived.delete(file.id);
      onProgress?.({ receivedBytes: file.bytes, totalBytes: file.bytes });
      return 'done';
    } catch (error) {
      if (this.pauseRequested) {
        webBuffers.set(file.id, chunks);
        webReceived.set(file.id, received);
        return 'paused';
      }
      if (this.cancelRequested) {
        webBuffers.delete(file.id);
        webReceived.delete(file.id);
        return 'cancelled';
      }
      throw error;
    } finally {
      this.webAbort = null;
      this.activeFileId = null;
    }
  }

  async pause(): Promise<string | undefined> {
    this.pauseRequested = true;
    if (this.webAbort) {
      this.webAbort.abort();
      return undefined;
    }
    if (this.nativeTask) {
      try {
        const result = await this.nativeTask.pauseAsync();
        this.activeResumeData = result.resumeData;
        return result.resumeData;
      } catch {
        return this.activeResumeData;
      }
    }
    return this.activeResumeData;
  }

  async cancel(): Promise<void> {
    this.cancelRequested = true;
    if (this.webAbort) {
      this.webAbort.abort();
      webBuffers.clear();
      webReceived.clear();
    }
    if (this.nativeTask) {
      try {
        await this.nativeTask.cancelAsync();
      } catch {
        // ignore
      }
    }
  }

  partialUri(file: PackFile, workspace: string): string {
    return joinPath(workspace, '.downloads', `${safeName(file.id)}.part`);
  }

  async promoteFile(file: PackFile, workspace: string): Promise<void> {
    if (Platform.OS === 'web') return;
    const partialUri = joinPath(workspace, '.downloads', `${safeName(file.id)}.part`);
    const targetUri = joinPath(workspace, file.path);
    const parent = targetUri.slice(0, targetUri.lastIndexOf('/'));
    await ensureDir(parent);
    await FileSystem.deleteAsync(targetUri, { idempotent: true });
    await FileSystem.moveAsync({ from: partialUri, to: targetUri });
  }

  async isFileComplete(file: PackFile, workspace: string): Promise<boolean> {
    if (Platform.OS === 'web') {
      return (webReceived.get(file.id) ?? 0) === file.bytes && !webBuffers.has(file.id);
    }
    const size = await fileSize(joinPath(workspace, file.path));
    return size === file.bytes;
  }

  async cleanup(workspace: string): Promise<void> {
    if (Platform.OS === 'web') {
      webBuffers.clear();
      webReceived.clear();
      return;
    }
    await FileSystem.deleteAsync(joinPath(workspace, '.downloads'), { idempotent: true });
    await FileSystem.deleteAsync(joinPath(workspace, '.staging'), { idempotent: true });
  }

  get currentFileId(): string | null {
    return this.activeFileId;
  }
}

export function itemProgress(item: DownloadItem): number {
  if (item.file.bytes <= 0) return 0;
  return Math.max(0, Math.min(1, item.receivedBytes / item.file.bytes));
}
