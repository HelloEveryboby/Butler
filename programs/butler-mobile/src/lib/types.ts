export type AppMode = 'remote' | 'standalone';

export interface AppSettings {
  mode: AppMode;
  remoteBaseUrl: string;
  remoteToken: string;
  standaloneBaseUrl: string;
  standaloneApiKey: string;
  standaloneModel: string;
}

export interface ChatStep {
  kind: string;
  title: string;
  detail: string;
  at: number;
}

export interface PendingAction {
  id: string;
  tool: string;
  summary: string;
  why?: string;
  risk_label?: string;
}

export interface ChatJob {
  job_id: string;
  session_id: string;
  status: 'running' | 'waiting_confirm' | 'done' | 'failed' | 'stopped' | string;
  result: string;
  error: string;
  stop_reason?: string;
  step_count: number;
  steps?: ChatStep[];
  pending?: PendingAction[];
  usage?: Record<string, unknown>;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: number;
  status: 'sending' | 'done' | 'failed' | 'stopped';
  error?: string;
  job?: ChatJob;
}

export interface Conversation {
  id: string;
  sessionId: string;
  mode: AppMode;
  title: string;
  createdAt: number;
  updatedAt: number;
  messages: ChatMessage[];
}

export interface Bootstrap {
  version: string;
  llm: {
    configured: boolean;
    model: string;
    provider_label?: string;
  };
}

export const DEFAULT_SETTINGS: AppSettings = {
  mode: 'remote',
  remoteBaseUrl: '',
  remoteToken: '',
  standaloneBaseUrl: 'https://api.deepseek.com',
  standaloneApiKey: '',
  standaloneModel: 'deepseek-chat',
};
