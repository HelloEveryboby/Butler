import type { ModelSource } from '../types';

export interface KeyTestResult {
  ok: boolean;
  latencyMs: number;
  detail: string;
  models?: string[];
}

function endpointFor(source: ModelSource, baseUrl: string): string {
  const root = baseUrl.replace(/\/+$/, '');
  if (source === 'local' && !/\/v1$/.test(root)) {
    return `${root}/api/tags`;
  }
  return `${root}/models`;
}

export async function testModelConnection(input: {
  source: ModelSource;
  baseUrl: string;
  key?: string;
  model?: string;
}): Promise<KeyTestResult> {
  const startedAt = Date.now();
  const endpoint = endpointFor(input.source, input.baseUrl);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch(endpoint, {
      method: 'GET',
      signal: controller.signal,
      headers: {
        Accept: 'application/json',
        ...(input.key ? { Authorization: `Bearer ${input.key}` } : {}),
      },
      cache: 'no-store',
    });
    const latencyMs = Date.now() - startedAt;
    if (response.status === 401 || response.status === 403) {
      return { ok: false, latencyMs, detail: 'Key 被拒绝（401/403），检查是否复制完整。' };
    }
    if (!response.ok) {
      return { ok: false, latencyMs, detail: `服务返回 HTTP ${response.status}` };
    }
    let models: string[] = [];
    try {
      const body = (await response.json()) as {
        data?: { id?: string }[];
        models?: { name?: string; model?: string }[];
      };
      models = (body.data ?? [])
        .map((item) => item.id)
        .filter((id): id is string => Boolean(id))
        .slice(0, 20);
      if (models.length === 0) {
        models = (body.models ?? [])
          .map((item) => item.name || item.model)
          .filter((id): id is string => Boolean(id))
          .slice(0, 20);
      }
    } catch {
      // 有些服务返回空 body，只要 2xx 就算连通
    }
    const matched = input.model && models.includes(input.model);
    return {
      ok: true,
      latencyMs,
      detail:
        models.length > 0
          ? `连通，返回 ${models.length} 个模型${input.model ? (matched ? '，包含默认模型' : '，未在列表中找到默认模型') : ''}。`
          : '连通，服务没有返回模型列表。',
      models,
    };
  } catch (error) {
    const latencyMs = Date.now() - startedAt;
    if (error instanceof Error && error.name === 'AbortError') {
      return { ok: false, latencyMs, detail: '连接超时（12 秒）。' };
    }
    return {
      ok: false,
      latencyMs,
      detail:
        error instanceof Error
          ? `连接失败：${error.message}`
          : '连接失败，检查地址与网络。',
    };
  } finally {
    clearTimeout(timer);
  }
}

export const PROVIDER_PRESETS = {
  deepseek: {
    label: 'DeepSeek',
    baseUrl: 'https://api.deepseek.com/v1',
    model: 'deepseek-chat',
  },
  openai: {
    label: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
  },
  local: {
    label: '本地',
    baseUrl: 'http://127.0.0.1:11434',
    model: 'llama3.2',
  },
} as const;
