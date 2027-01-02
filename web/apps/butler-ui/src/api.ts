/**
 * 与 FastAPI 网关的唯一通道。
 *
 * 后端只有一个泛化入口 POST /api/features/{module}/{action}，
 * 所有页面都从这里走，不在前端拼 REST 路径。
 */

export interface Money {
  currency: string;
  total: number;
}

export interface PeriodStats {
  calls: number;
  tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  priced_calls: number;
  unpriced_calls: number;
  cost: Money[];
}

export interface Bootstrap {
  version: string;
  llm: {
    configured: boolean;
    sources: string[];
    model: string;
    provider?: string;
    provider_label?: string;
    key_env?: string;
    key_hint?: string;
    providers?: LlmProvider[];
    env_file?: string;
  };
  onboarding?: Onboarding;
  permission: {
    mode: string;
    auto_confirm: boolean;
    confirm_enabled: boolean;
    confirm_timeout_seconds: number;
  };
  examples: { title: string; text: string; why: string }[];
  paths: { memory: string; data: string };
  waiting: number;
  server_time: number;
  screens: { id: string; title: string }[];
}

export interface LlmProvider {
  id: string;
  label: string;
  key_env: string;
  model: string;
  configured: boolean;
}

export interface ChecklistItem {
  id: string;
  title: string;
  done: boolean;
  detail: string;
  action: string;
}

export interface Onboarding {
  items: ChecklistItem[];
  done: number;
  total: number;
  complete: boolean;
}

export interface ActivityItem {
  kind: "run" | "chat" | "approval" | "edit";
  ref: string;
  title: string;
  at: number;
  at_local: string | null;
  status: string;
  detail: string;
  evidence: string[];
  task_id?: string;
  tool?: string;
  risk?: string;
  risk_label?: string;
  why?: string;
  arguments?: Record<string, unknown>;
  duration_ms?: number | null;
  paths?: string[];
}

export interface TodayData {
  date: string;
  weekday: string;
  done: ActivityItem[];
  waiting: ActivityItem[];
  active: ActivityItem[];
  next: { task_id: string; name: string; at: number; at_local: string | null; plan: string; last_status: string | null }[];
  cost: { today: Money[]; calls: number; tokens: number; month: Money[]; unpriced_calls: number };
  counts: { done: number; failed?: number; waiting: number; active: number; next: number };
  empty: boolean;
  schedule_error?: string | null;
}

export interface ActivityData {
  items: ActivityItem[];
  runs: ActivityItem[];
  jobs: ActivityItem[];
  approvals: ActivityItem[];
  turns: { turn: number; files: number; edits: number; paths: string[]; at: string }[];
  turn_count: number;
  window_days: number;
  empty: boolean;
}

export interface MemoryItem {
  id: number;
  task: string;
  summary: string;
  tools: string[];
  status: string | null;
  created_at: number;
}

export interface MemoryData {
  items: MemoryItem[];
  stats: { count: number; latest: number | null };
  query: string;
  markdown_excerpt: string;
  memory_dir: string;
  empty: boolean;
}

export interface BillingData extends PeriodStats {
  today: PeriodStats;
  month: PeriodStats;
  by_model: { model: string; calls: number; tokens: number; priced_calls: number; cost: Money[] }[];
  by_task: { task: string; calls: number; tokens: number; cost: Money[] }[];
  by_day: { day: string; calls: number; tokens: number; cost: Money[] }[];
  recent: { at: number; model: string; task: string; tokens: number; cost: Money | null }[];
  window_days: number;
  path: string;
  empty: boolean;
  hint?: string;
  budget: { max_cost: number; max_tokens: number; model: string };
}

export interface ChatStep {
  kind: string;
  title: string;
  detail: string;
  at: number;
}

export interface PendingAction {
  id: string;
  created_at: number;
  tool: string;
  arguments: Record<string, unknown>;
  summary: string;
  risk?: string;
  risk_label?: string;
  why?: string;
  status: string;
  session_id: string | null;
  job_id: string | null;
}

/** 计划模式：一个工作项 = 一个选项卡。 */
export interface PlanTab {
  id: string;
  title: string;
  status: "pending" | "decided" | "skipped" | "done" | "failed" | string;
  selection: "single" | "multi" | string;
  chosen: number;
  active: boolean;
}

export interface PlanOption {
  id: string;
  label: string;
  detail: string;
  checked: boolean;
}

/** 面板收起后的窄条信息：已定几项、还能不能回滚改方向。 */
export interface PlanOverview {
  session_id: string;
  state: string;
  can_rollback: boolean;
  items: { id: string; title: string; status: string }[];
}

export interface PlanPanel {
  session_id: string;
  goal: string;
  state: string;
  progress: { decided: number; total: number };
  tabs: PlanTab[];
  active_tab: string;
  question: string;
  hint: string;
  selection: "single" | "multi" | string;
  selection_label: string;
  options: PlanOption[];
  custom_input: { enabled: boolean; placeholder: string; value: string };
  actions: { start: boolean; back: boolean; skip: boolean };
}

export interface ChatJob {
  job_id: string;
  text: string;
  session_id: string;
  status: "running" | "waiting_confirm" | "done" | "failed" | "stopped" | string;
  started_at: number;
  ended_at: number | null;
  result: string;
  stop_reason: string;
  error: string;
  usage: Record<string, unknown>;
  pending?: PendingAction[];
  plan?: PlanPanel | null;
  plan_overview?: PlanOverview | null;
  steps?: ChatStep[];
  step_count: number;
  turns?: { turn: number; files: number; edits: number; paths: string[]; at: string }[];
  changed_files?: number;
}

export interface SoftwareItem {
  name: string;
  version: string;
  publisher: string;
  install_location: string;
  size: number;
  size_text: string;
  source: string;
  package: string;
}

export interface SoftwareFile {
  path: string;
  kind: string;
  size: number;
  size_text: string;
  safe: boolean;
  reason: string;
}

export interface SoftwareRegistry {
  full: string;
  hive: string;
  path: string;
  allowed: boolean;
  reason: string;
}

export interface SoftwarePlan {
  name: string;
  version: string;
  publisher: string;
  source: string;
  install_location: string;
  uninstaller: { kind: string; command: string };
  files: SoftwareFile[];
  registry: SoftwareRegistry[];
  needs_elevation: boolean;
  notes: string[];
}

export interface QuarantineEntry {
  origin: string;
  stored: string;
  size: number;
  kind: string;
}

export interface QuarantineRecord {
  id: string;
  reason: string;
  created_at: number;
  created_text: string;
  size: number;
  entries: QuarantineEntry[];
  restored_at: number | null;
  purged_at: number | null;
}

export interface ScheduleTask {
  id: string;
  name: string;
  description: string;
  prompt: string;
  plan: string;
  enabled: boolean;
  deleted: boolean;
  next_run: number | null;
  next_run_local: string | null;
  last_run: number | null;
  last_run_local: string | null;
  last_status: string | null;
  last_error: string | null;
  policy_text?: string;
}

export interface ScheduleRun {
  id: string;
  status: string;
  started_at: number;
  output: string;
  error: string;
  evidence: string[];
  duration_ms: number | null;
}

const TOKEN_KEY = "butler.ui.token";
const BASE_KEY = "butler.ui.base";

export class ApiError extends Error {
  readonly code: string;
  constructor(message: string, code = "error") {
    super(message);
    this.name = "ApiError";
    this.code = code;
  }
}

/**
 * 令牌只放在 sessionStorage：关掉标签页就没了。
 *
 * 之前存在 localStorage，等于同一台机器上任何脚本都能在半年后读到它；
 * 面板是本地工具，没必要为「下次免输」付这个代价。旧值会在第一次读取时迁走并删除。
 */
let memoryToken = "";

export function getToken(): string {
  if (memoryToken) return memoryToken;
  try {
    const legacy = localStorage.getItem(TOKEN_KEY);
    if (legacy) {
      localStorage.removeItem(TOKEN_KEY);
      sessionStorage.setItem(TOKEN_KEY, legacy);
      memoryToken = legacy;
      return legacy;
    }
    memoryToken = sessionStorage.getItem(TOKEN_KEY) ?? "";
    return memoryToken;
  } catch {
    return memoryToken;
  }
}

export function setToken(token: string): void {
  memoryToken = token.trim();
  try {
    sessionStorage.setItem(TOKEN_KEY, memoryToken);
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    // 隐私模式下 sessionStorage 也可能不可用，退化成只存在内存里
  }
}

export function clearToken(): void {
  memoryToken = "";
  try {
    sessionStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    // 忽略
  }
}

export function getBase(): string {
  try {
    return localStorage.getItem(BASE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setBase(base: string): void {
  localStorage.setItem(BASE_KEY, base.trim().replace(/\/+$/, ""));
}

/** 首次进入时从地址栏 #t=<token> 取令牌，取完就擦掉，避免留在历史里。 */
export function adoptTokenFromHash(): string | null {
  const hash = window.location.hash;
  const match = /[#&]t=([A-Za-z0-9._~-]+)/.exec(hash);
  if (!match) return null;
  const token = match[1];
  setToken(token);
  const cleaned = hash.replace(/[#&]t=[A-Za-z0-9._~-]+/, "");
  history.replaceState(null, "", window.location.pathname + window.location.search + cleaned);
  return token;
}

export async function call<T>(action: string, payload: Record<string, unknown> = {}): Promise<T> {
  return callModule<T>("ui", action, payload);
}

/** 同一个泛化入口，换模块。定时任务用 "schedule"，其余页面用 "ui"。 */
export async function callModule<T>(
  module: string,
  action: string,
  payload: Record<string, unknown> = {},
): Promise<T> {
  const token = getToken();
  const base = getBase();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(`${base}/api/features/${module}/${action}`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
  } catch (error) {
    window.dispatchEvent(new CustomEvent("butler:network-error"));
    throw new ApiError("连不上网关。确认 butler 正在运行，且地址填对了。", "network");
  }
  window.dispatchEvent(new CustomEvent("butler:network-ok"));

  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      throw new ApiError(`响应不是 JSON（HTTP ${response.status}）`, "bad_response");
    }
  }
  if (response.status === 401) {
    throw new ApiError("令牌不对或已失效。用 butler open 重新打开一次。", "unauthorized");
  }
  if (response.status === 500 && body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail?: string }).detail;
    if (detail === "API token is not configured.") {
      throw new ApiError("网关没配访问令牌。先在终端跑 butler config 设置 rest_api_bearer_token。", "no_token");
    }
  }
  if (!response.ok) {
    throw new ApiError(`HTTP ${response.status}`, "http");
  }
  const data = body as { success?: boolean; code?: string; error?: string } | null;
  if (!data) throw new ApiError("空响应", "empty");
  if (data.success === false) {
    throw new ApiError(data.error ?? "请求失败", data.code ?? "error");
  }
  return data as T;
}


// ── 客户端壳层（关于 / 搜索 / 通知 / 反馈 / 会话） ───────────────────

export interface ChangelogEntry {
  version: string;
  date: string;
  items: string[];
}

export interface AboutInfo {
  name: string;
  version: string;
  build: { commit: string; date: string };
  python: string;
  platform: string;
  hostname: string;
  data_dir: string;
  memory_dir: string;
  license: string;
  links: { repo: string; issues: string };
  changelog: ChangelogEntry[];
  started_at: number;
}

export interface SearchHit {
  id: string;
  title: string;
  detail: string;
  zone: string | null;
  kind: string;
}

export interface SearchGroup {
  id: string;
  title: string;
  items: SearchHit[];
}

export interface SearchResult {
  query: string;
  groups: SearchGroup[];
  total: number;
}

export interface Notice {
  id: string;
  kind: string;
  tone: string;
  title: string;
  detail: string;
  at: number;
  zone: string | null;
  action?: string;
}

export interface NotificationResult {
  items: Notice[];
  count: number;
  generated_at: number;
}

export interface SessionRecord {
  id: string;
  ua: string;
  platform: string;
  screen: string;
  first_seen: number;
  last_seen: number;
}

export interface SessionInfo {
  hostname: string;
  platform: string;
  python: string;
  version: string;
  started_at: number;
  uptime_seconds: number;
  data_dir: string;
  token_mode: string;
  sessions: SessionRecord[];
}

export interface FeedbackResult {
  id: string;
  created_at: number;
  path: string;
}
