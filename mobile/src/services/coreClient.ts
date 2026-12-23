import { defaultCoreUrl } from '../lib/packs';

let session = {
  baseUrl: defaultCoreUrl(),
  token: undefined as string | undefined,
};

export class CoreClientError extends Error {
  status?: number;
  code?: string;

  constructor(message: string, status?: number, code?: string) {
    super(message);
    this.name = 'CoreClientError';
    this.status = status;
    this.code = code;
  }
}

export function configureCoreSession(next: { baseUrl?: string; token?: string }): void {
  if (next.baseUrl) session.baseUrl = next.baseUrl.replace(/\/+$/, '');
  if (next.token !== undefined) session.token = next.token;
}

export function coreSession(): { baseUrl: string; token?: string } {
  return { ...session };
}

async function request<T>(path: string, init: RequestInit = {}, timeoutMs = 20000): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${session.baseUrl}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        Accept: 'application/json',
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...(session.token ? { Authorization: `Bearer ${session.token}` } : {}),
        ...(init.headers ?? {}),
      },
    });
    const text = await response.text();
    let body: unknown = null;
    try {
      body = text ? JSON.parse(text) : null;
    } catch {
      body = text;
    }
    if (!response.ok) {
      const detail =
        body && typeof body === 'object' && 'detail' in body
          ? String((body as { detail: unknown }).detail)
          : `HTTP ${response.status}`;
      throw new CoreClientError(detail, response.status);
    }
    return body as T;
  } catch (error) {
    if (error instanceof CoreClientError) throw error;
    if (error instanceof Error && error.name === 'AbortError') {
      throw new CoreClientError('连接内核超时', undefined, 'timeout');
    }
    throw new CoreClientError(
      error instanceof Error ? error.message : '无法连接本机内核',
      undefined,
      'network',
    );
  } finally {
    clearTimeout(timer);
  }
}

export interface LlmStatus {
  provider: string;
  provider_label: string;
  key_env: string;
  key_hint: string;
  configured: boolean;
  model: string;
  base_url: string;
  env_file: string;
  providers: {
    id: string;
    label: string;
    key_env: string;
    model: string;
    configured: boolean;
  }[];
}

export interface LlmSettingsResponse {
  success: boolean;
  status: LlmStatus;
  checklist?: unknown[];
}

export interface SaveLlmResponse {
  success: boolean;
  saved?: boolean;
  error?: string;
  code?: string;
  status?: LlmStatus;
}

export async function getBootstrap(): Promise<Record<string, unknown>> {
  return request('/api/features/ui/bootstrap', { method: 'POST', body: '{}' });
}

export async function getLlmStatus(): Promise<LlmStatus> {
  const response = await request<LlmSettingsResponse>('/api/features/ui/settings/llm', {
    method: 'POST',
    body: '{}',
  });
  if (!response.success || !response.status) {
    throw new CoreClientError('内核没有返回模型配置');
  }
  return response.status;
}

export async function saveLlm(payload: {
  provider: string;
  key: string;
  model?: string;
}): Promise<SaveLlmResponse> {
  return request<SaveLlmResponse>('/api/features/ui/settings/llm/save', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}
