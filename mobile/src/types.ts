import type { IconName } from './theme/icons';

export type PlanId = 'lite' | 'standard' | 'full';

export type CheckState = 'ok' | 'warn' | 'fix';

export interface CheckResult {
  id: string;
  icon: IconName;
  title: string;
  detail: string;
  state: CheckState;
  action?: string;
}

export interface Plan {
  id: PlanId;
  name: string;
  size: string;
  sizeMB: number;
  desc: string;
  items: string[];
  badge?: string;
}

export interface QueueItem {
  id: string;
  name: string;
  detail: string;
  size: string;
  sizeMB: number;
}

export interface EnvComponent {
  id: string;
  name: string;
  version: string;
  size: string;
  state: 'ok' | 'off';
  note: string;
}

export interface EnvironmentInfo {
  health: string;
  lastCheck: string;
  storageUsed: string;
  storageFree: string;
  gateway: string;
  model: string;
  components: EnvComponent[];
}

export interface SkillSummary {
  id: string;
  name: string;
  icon: IconName;
  desc: string;
  version: string;
  state: 'running' | 'installed' | 'idle';
}

export type Provider = 'local' | 'deepseek' | 'openai';

export interface SetupConfig {
  provider: Provider;
  model: string;
  workDir: string;
  token: string;
  blockExternal: boolean;
  localOnly: boolean;
}
