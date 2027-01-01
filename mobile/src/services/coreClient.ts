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
    throw new CoreClientError('连不上本机内核，确认它已经启动后再试。', undefined, 'network');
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

export interface BootstrapExample {
  title: string;
  text: string;
  why?: string;
}

export interface BootstrapPayload {
  success?: boolean;
  version?: string;
  llm?: {
    provider?: string;
    provider_label?: string;
    configured?: boolean;
    model?: string;
  };
  onboarding?: { done: number; total: number; complete: boolean };
  waiting?: number;
  examples?: BootstrapExample[];
  server_time?: number;
}

export async function getBootstrap(): Promise<BootstrapPayload> {
  return request<BootstrapPayload>('/api/features/ui/bootstrap', {
    method: 'POST',
    body: '{}',
  });
}

export interface ChatStep {
  kind: string;
  title: string;
  detail?: string;
  at: number;
}

export interface ChatJob {
  job_id: string;
  text?: string;
  session_id: string;
  role?: string;
  status: string;
  started_at?: number;
  ended_at?: number | null;
  result?: string;
  stop_reason?: string | null;
  error?: string | null;
  step_count?: number;
  steps?: ChatStep[];
  pending_ids?: string[];
}

export interface ApprovalAction {
  id: string;
  tool?: string;
  summary?: string;
  why?: string;
  risk?: string;
  risk_label?: string;
  status?: string;
  job_id?: string;
  created_at?: number;
}

interface ChoreResponse<T> {
  success: boolean;
  error?: string;
  code?: string;
  job?: T;
}

export async function startChat(text: string, sessionId?: string): Promise<ChatJob> {
  const body = await request<ChoreResponse<ChatJob>>('/api/features/ui/chat/start', {
    method: 'POST',
    body: JSON.stringify(sessionId ? { text, session_id: sessionId } : { text }),
  });
  if (!body.job) throw new CoreClientError(body.error ?? '内核没有返回作业', undefined, body.code);
  return body.job;
}

export async function pollChat(
  jobId: string,
): Promise<{ job: ChatJob; pending: ApprovalAction[] }> {
  const body = await request<
    ChoreResponse<ChatJob> & { pending?: ApprovalAction[] }
  >('/api/features/ui/chat/poll', {
    method: 'POST',
    body: JSON.stringify({ job_id: jobId }),
  });
  if (!body.job) throw new CoreClientError(body.error ?? '作业不存在或已过期', undefined, body.code);
  return { job: body.job, pending: body.pending ?? [] };
}

export async function stopChat(jobId: string): Promise<ChatJob | undefined> {
  const body = await request<ChoreResponse<ChatJob>>('/api/features/ui/chat/stop', {
    method: 'POST',
    body: JSON.stringify({ job_id: jobId }),
  });
  return body.job;
}

export interface TodayItem {
  kind: 'chat' | 'approval' | 'schedule' | 'edit' | string;
  ref?: string;
  title: string;
  at: number;
  at_local?: string;
  status?: string;
  detail?: string;
}

export interface MoneyRow {
  currency: string;
  total: number;
}

export interface TodayUpcoming {
  task_id: string;
  name: string;
  at: number;
  at_local?: string;
  plan?: string;
  last_status?: string | null;
}

export interface TodayPayload {
  date: string;
  weekday: string;
  done: TodayItem[];
  waiting: TodayItem[];
  active: TodayItem[];
  next: TodayUpcoming[];
  cost: {
    today: MoneyRow[];
    calls: number;
    tokens: number;
    month: MoneyRow[];
    unpriced_calls: number;
  };
  counts: { done: number; failed: number; waiting: number; active: number; next: number };
  empty: boolean;
  schedule_error?: string | null;
}

export async function getToday(): Promise<TodayPayload> {
  return request<TodayPayload>('/api/features/ui/today', { method: 'POST', body: '{}' });
}

export async function getOpenApprovals(): Promise<ApprovalAction[]> {
  const body = await request<{ open?: ApprovalAction[] }>(
    '/api/features/ui/approvals/list',
    { method: 'POST', body: '{}' },
  );
  return body.open ?? [];
}

export async function respondApproval(
  id: string,
  approved: boolean,
  note?: string,
): Promise<void> {
  const body = await request<{ success: boolean; error?: string; code?: string }>(
    '/api/features/ui/approvals/respond',
    {
      method: 'POST',
      body: JSON.stringify({ id, approved, note: note ?? (approved ? '在手机端允许' : '在手机端拒绝') }),
    },
  );
  if (!body.success) throw new CoreClientError(body.error ?? '确认没有生效', undefined, body.code);
}

export async function clearLlm(provider?: string): Promise<{ success: boolean; error?: string }> {
  return request('/api/features/ui/settings/llm/clear', {
    method: 'POST',
    body: JSON.stringify(provider ? { provider } : {}),
  });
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

// ── 活动 / 记忆 / 账单：对应内核 ui_api 的同名动作 ──────────────────

export interface ActivityItem {
  kind: 'run' | 'chat' | 'approval' | 'edit' | string;
  ref?: string | null;
  title: string;
  at: number;
  at_local?: string | null;
  status?: string | null;
  detail?: string | null;
  evidence?: string[];
  tool?: string | null;
  risk?: string | null;
  risk_label?: string | null;
  why?: string | null;
  paths?: string[];
}

export interface ActivityPayload {
  success?: boolean;
  error?: string;
  items: ActivityItem[];
  turns: ActivityItem[];
  turn_count: number;
  window_days: number;
  empty: boolean;
}

export interface MemoryItem {
  id: number;
  task?: string;
  summary?: string;
  status?: string;
  tools?: string[];
  created_at?: number;
}

export interface MemoryPayload {
  success?: boolean;
  error?: string;
  items: MemoryItem[];
  markdown_excerpt?: string;
  memory_dir?: string;
  empty: boolean;
}

export interface MoneyBucket {
  currency: string;
  total: number;
}

export interface PeriodStats {
  calls: number;
  tokens: number;
  cost: MoneyBucket[];
  unpriced_calls?: number;
}

export interface BillingRow {
  calls?: number;
  tokens?: number;
  model?: string;
  task?: string;
  day?: string;
  cost?: MoneyBucket[];
}

export interface BillingPayload {
  success?: boolean;
  error?: string;
  today: PeriodStats;
  month: PeriodStats;
  by_model: BillingRow[];
  by_task: BillingRow[];
  by_day: BillingRow[];
  recent: unknown[];
  budget?: { max_cost: number; max_tokens: number; model: string };
  hint?: string;
  empty?: boolean;
}

export async function getActivity(limit = 40, days = 7): Promise<ActivityPayload> {
  return request<ActivityPayload>('/api/features/ui/activity', {
    method: 'POST',
    body: JSON.stringify({ limit, days }),
  });
}

export async function getMemory(query = ''): Promise<MemoryPayload> {
  return request<MemoryPayload>('/api/features/ui/memory/list', {
    method: 'POST',
    body: JSON.stringify({ query }),
  });
}

export async function deleteMemory(id: number): Promise<{ success: boolean; error?: string }> {
  return request('/api/features/ui/memory/delete', {
    method: 'POST',
    body: JSON.stringify({ id }),
  });
}

export async function getBilling(days = 14): Promise<BillingPayload> {
  return request<BillingPayload>('/api/features/ui/billing', {
    method: 'POST',
    body: JSON.stringify({ days }),
  });
}

// ── 软件与隔离区：对应 software/* ──────────────────────────────────

export interface SoftwareItem {
  name: string;
  size?: number;
  version?: string;
  install_location?: string;
}

export interface SoftwarePlan {
  status?: string;
  message?: string;
  name?: string;
  files?: string[];
  registry?: string[];
  size?: number;
}

export interface QuarantineItem {
  id: string;
  name?: string;
  at?: string;
  size?: number;
  path?: string;
}

interface SoftwareResponse<T> {
  success?: boolean;
  error?: string;
  count?: number;
  items?: T[];
  plan?: SoftwarePlan;
  result?: Record<string, unknown>;
}

export async function listSoftware(query = ''): Promise<{ items: SoftwareItem[]; error?: string }> {
  const body = await request<SoftwareResponse<SoftwareItem>>('/api/features/ui/software/list', {
    method: 'POST',
    body: JSON.stringify({ query }),
  });
  return { items: body.items ?? [], error: body.success === false ? body.error : undefined };
}

export async function planSoftware(name: string): Promise<{ plan?: SoftwarePlan; error?: string }> {
  const body = await request<SoftwareResponse<SoftwareItem>>('/api/features/ui/software/plan', {
    method: 'POST',
    body: JSON.stringify({ name }),
  });
  return { plan: body.plan, error: body.success === false ? body.error : undefined };
}

export async function applySoftware(payload: {
  name: string;
  files?: string[];
  registry?: string[];
  dry_run?: boolean;
  run_uninstaller?: boolean;
}): Promise<{ result?: Record<string, unknown>; error?: string }> {
  const body = await request<SoftwareResponse<SoftwareItem>>('/api/features/ui/software/apply', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  return { result: body.result, error: body.success === false ? body.error : undefined };
}

export async function listQuarantine(limit = 20): Promise<{ items: QuarantineItem[]; error?: string }> {
  const body = await request<SoftwareResponse<QuarantineItem>>(
    '/api/features/ui/software/quarantine',
    { method: 'POST', body: JSON.stringify({ limit }) },
  );
  return { items: body.items ?? [], error: body.success === false ? body.error : undefined };
}

export async function restoreQuarantine(id: string): Promise<{ error?: string }> {
  const body = await request<SoftwareResponse<QuarantineItem>>(
    '/api/features/ui/software/restore',
    { method: 'POST', body: JSON.stringify({ id }) },
  );
  return { error: body.success === false ? body.error : undefined };
}

export async function purgeQuarantine(id: string): Promise<{ error?: string }> {
  const body = await request<SoftwareResponse<QuarantineItem>>(
    '/api/features/ui/software/purge',
    { method: 'POST', body: JSON.stringify({ id }) },
  );
  return { error: body.success === false ? body.error : undefined };
}
