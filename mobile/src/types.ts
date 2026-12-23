export type CheckStatus = 'idle' | 'running' | 'pass' | 'warn' | 'fail';

export type EnvironmentCheckId =
  | 'storage'
  | 'memory'
  | 'network'
  | 'battery'
  | 'notifications'
  | 'system';

export type FixKind =
  | 'clear_cache'
  | 'request_notifications'
  | 'open_settings'
  | 'open_battery'
  | 'open_update'
  | 'none';

export interface EnvironmentCheck {
  id: EnvironmentCheckId;
  title: string;
  detail: string;
  status: CheckStatus;
  /** 失败是否阻断安装（建议项不阻断） */
  blocking: boolean;
  fix?: {
    kind: FixKind;
    label: string;
  };
  measured?: string;
}

export type PackId = 'lite' | 'standard' | 'full';

export interface PackMeta {
  id: PackId;
  name: string;
  tagline: string;
  sizeLabel: string;
  bytes: number;
  recommended?: boolean;
  contents: string[];
}

export interface PackFile {
  id: string;
  name: string;
  url: string;
  bytes: number;
  /** 相对工作目录的解压/落盘路径 */
  path: string;
  kind: 'core' | 'model' | 'skill' | 'asset';
  sha256?: string;
}

export interface PackManifest {
  version: string;
  generatedAt?: string;
  packs: Record<PackId, { files: PackFile[] }>;
}

export type DownloadStatus =
  | 'pending'
  | 'downloading'
  | 'paused'
  | 'verifying'
  | 'done'
  | 'failed';

export interface DownloadItem {
  file: PackFile;
  status: DownloadStatus;
  receivedBytes: number;
  error?: string;
  resumeData?: string;
}

export type InstallPhase =
  | 'idle'
  | 'preparing'
  | 'downloading'
  | 'paused'
  | 'verifying'
  | 'extracting'
  | 'starting'
  | 'done'
  | 'failed'
  | 'cancelled';

export interface InstallLog {
  at: number;
  level: 'info' | 'warn' | 'error' | 'success';
  text: string;
}

export interface InstallSnapshot {
  packId: PackId;
  phase: InstallPhase;
  manifestVersion?: string;
  items: DownloadItem[];
  logs: InstallLog[];
  startedAt: number;
  updatedAt: number;
  completedAt?: number;
  error?: string;
  serviceReady?: boolean;
  coreUrl?: string;
  totalBytes?: number;
  completedBytes?: number;
  pauseReason?: string;
}

export type ModelSource = 'local' | 'deepseek' | 'openai';

export interface PrivacySettings {
  localFirst: boolean;
  diagnostics: boolean;
  autoUpdate: boolean;
}

export interface ButlerConfig {
  modelSource: ModelSource;
  baseUrl: string;
  model: string;
  workspaceDir: string;
  privacy: PrivacySettings;
  configuredAt?: number;
}

export interface ServiceRuntime {
  running: boolean;
  url: string;
  token?: string;
  workspace?: string;
  embedded: boolean;
  detail?: string;
}

export type LoadPhase = 'boot' | 'ready';

export interface CoreHealth {
  status: string;
  service?: string;
  version?: string;
}
