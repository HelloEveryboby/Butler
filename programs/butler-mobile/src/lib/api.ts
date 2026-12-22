import { toModelMessages } from './conversation';
import type { AppSettings, Bootstrap, ChatJob, ChatMessage } from './types';

export class ApiError extends Error {
  readonly code: string;
  readonly status?: number;

  constructor(message: string, code = 'error', status?: number) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
  }
}

type FetchImpl = typeof fetch;

interface RequestOptions {
  method?: 'GET' | 'POST';
  token?: string;
  body?: Record<string, unknown>;
  signal?: AbortSignal;
  timeoutMs?: number;
  fetchImpl?: FetchImpl;
  networkMessage?: string;
}

function errorText(body: unknown, fallback: string): string {
  if (!body || typeof body !== 'object') return fallback;
  const data = body as {
    detail?: unknown;
    error?: unknown;
  };
  if (typeof data.detail === 'string') return data.detail;
  if (typeof data.error === 'string') return data.error;
  if (data.error && typeof data.error === 'object') {
    const message = (data.error as { message?: unknown }).message;
    if (typeof message === 'string') return message;
  }
  return fallback;
}

async function requestJson<T>(url: string, options: RequestOptions = {}): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const timeoutMs = options.timeoutMs ?? 30_000;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const forwardAbort = () => controller.abort();
  if (options.signal?.aborted) controller.abort();
  options.signal?.addEventListener('abort', forwardAbort, { once: true });

  const headers: Record<string, string> = { Accept: 'application/json' };
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  if (options.token) headers.Authorization = `Bearer ${options.token}`;

  try {
    const response = await (options.fetchImpl ?? fetch)(url, {
      method: options.method ?? 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
    });
    const text = await response.text();
    let body: unknown = null;
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        throw new ApiError(`服务返回的不是 JSON（HTTP ${response.status}）`, 'bad_response');
      }
    }
    if (!response.ok) {
      const message =
        response.status === 401
          ? '访问令牌或 API Key 不正确，请检查后重试。'
          : errorText(body, `请求失败（HTTP ${response.status}）`);
      throw new ApiError(message, response.status === 401 ? 'unauthorized' : 'http', response.status);
    }
    if (!body || typeof body !== 'object') throw new ApiError('服务返回了空响应', 'empty');
    const result = body as T & { success?: boolean; error?: string; code?: string };
    if (result.success === false) {
      throw new ApiError(result.error || '请求失败', result.code || 'error');
    }
    return result;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (timedOut) throw new ApiError('请求超时，请检查网络后重试。', 'timeout');
    if (options.signal?.aborted) throw new ApiError('已停止本次对话。', 'aborted');
    throw new ApiError(
      options.networkMessage || '无法连接服务，请检查地址、网络和 TLS 证书。',
      'network',
    );
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener('abort', forwardAbort);
  }
}

export function normalizeBaseUrl(raw: string, label = '服务地址'): string {
  const value = raw.trim().replace(/\/+$/, '');
  if (!value) throw new ApiError(`请先填写${label}。`, 'invalid_url');
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new ApiError(`${label}格式不正确，应类似 https://example.com。`, 'invalid_url');
  }
  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
    throw new ApiError(`${label}只支持 HTTP 或 HTTPS。`, 'invalid_url');
  }
  if (parsed.username || parsed.password || parsed.search || parsed.hash) {
    throw new ApiError(`${label}不能包含账号、密码、查询参数或锚点。`, 'invalid_url');
  }
  return value;
}

function remoteCall<T>(
  settings: AppSettings,
  action: string,
  payload: Record<string, unknown> = {},
  fetchImpl?: FetchImpl,
  signal?: AbortSignal,
): Promise<T> {
  const base = normalizeBaseUrl(settings.remoteBaseUrl, 'Butler 地址');
  if (!settings.remoteToken.trim()) throw new ApiError('请先填写 Butler 访问令牌。', 'no_token');
  return requestJson<T>(`${base}/api/features/ui/${action}`, {
    method: 'POST',
    token: settings.remoteToken.trim(),
    body: payload,
    fetchImpl,
    signal,
    networkMessage: '连不上 Butler。请确认服务已启动、手机与其网络互通，并信任网关证书。',
  });
}

export async function testRemoteConnection(
  settings: AppSettings,
  fetchImpl?: FetchImpl,
): Promise<Bootstrap> {
  const base = normalizeBaseUrl(settings.remoteBaseUrl, 'Butler 地址');
  await requestJson(`${base}/healthz`, {
    fetchImpl,
    timeoutMs: 10_000,
    networkMessage: '连不上 Butler。请检查地址、端口、网络和 TLS 证书。',
  });
  return remoteCall<Bootstrap>(settings, 'bootstrap', {}, fetchImpl);
}

export function startRemoteChat(
  settings: AppSettings,
  text: string,
  sessionId: string,
  fetchImpl?: FetchImpl,
): Promise<{ job: ChatJob }> {
  return remoteCall(settings, 'chat/start', { text, session_id: sessionId }, fetchImpl);
}

export function pollRemoteChat(
  settings: AppSettings,
  jobId: string,
  fetchImpl?: FetchImpl,
): Promise<{ job: ChatJob }> {
  return remoteCall(settings, 'chat/poll', { job_id: jobId }, fetchImpl);
}

export function stopRemoteChat(
  settings: AppSettings,
  jobId: string,
  fetchImpl?: FetchImpl,
): Promise<{ job: ChatJob }> {
  return remoteCall(settings, 'chat/stop', { job_id: jobId }, fetchImpl);
}

export function respondRemoteApproval(
  settings: AppSettings,
  id: string,
  approved: boolean,
  fetchImpl?: FetchImpl,
): Promise<{ success: boolean }> {
  return remoteCall(
    settings,
    'approvals/respond',
    { id, approved, note: approved ? '在手机端允许' : '在手机端拒绝' },
    fetchImpl,
  );
}

function responseContent(body: unknown): string {
  const data = body as {
    choices?: { message?: { content?: unknown } }[];
  };
  const content = data.choices?.[0]?.message?.content;
  if (typeof content === 'string') return content.trim();
  if (Array.isArray(content)) {
    return content
      .map((part) =>
        part && typeof part === 'object' && typeof part.text === 'string' ? part.text : '',
      )
      .join('')
      .trim();
  }
  return '';
}

export async function sendStandaloneMessage(
  settings: AppSettings,
  messages: ChatMessage[],
  signal?: AbortSignal,
  fetchImpl?: FetchImpl,
): Promise<string> {
  const base = normalizeBaseUrl(settings.standaloneBaseUrl, '模型 API 地址');
  if (!settings.standaloneApiKey.trim()) throw new ApiError('请先填写模型 API Key。', 'no_key');
  const model = settings.standaloneModel.trim();
  if (!model) throw new ApiError('请先填写模型名称。', 'no_model');
  const endpoint = base.endsWith('/chat/completions') ? base : `${base}/chat/completions`;
  const history = toModelMessages(messages);
  const body = await requestJson<unknown>(endpoint, {
    method: 'POST',
    token: settings.standaloneApiKey.trim(),
    body: {
      model,
      stream: false,
      messages: [
        {
          role: 'system',
          content:
            '你是 Butler，一位克制、可靠的中文智能管家。当前为手机独立对话模式，没有电脑文件、系统控制或 Butler 工具权限；不要声称执行了这些操作。回答应清楚、简洁、诚实。',
        },
        ...history,
      ],
    },
    signal,
    fetchImpl,
    timeoutMs: 120_000,
    networkMessage: '无法连接模型服务，请检查 API 地址和网络。',
  });
  const content = responseContent(body);
  if (!content) throw new ApiError('模型没有返回可显示的内容。', 'empty_content');
  return content;
}
