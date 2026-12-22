/**
 * AUTO-GENERATED — 由 web/scripts/gen-types.mjs 从 web/contract.json 生成。
 * 字段来源：butler/core/schedule_api.py
 * 不要手改；改 Python 的字段表后重新导出契约再生成。
 */

export type Mode = "continue" | "new" | "standalone";
export type NotifyPolicy = "important" | "every" | "failures" | "off";
export type NotifyChannel = "desktop" | "im";
export type ScheduleKind = "once" | "every_minutes" | "every_hours" | "daily" | "weekdays" | "weekly" | "monthly" | "cron";

export interface Choice {
  value: string;
  label: string;
  needs?: string[];
}

export interface TaskPolicy {
  allow_domains: string[];
  deny_domains: string[];
  read_only: boolean;
  allow_spend: boolean;
  max_spend: number | null;
  max_actions: number;
}

export interface ScheduleTask {
  id: string;
  name: string;
  description: string;
  prompt: string;
  plan: string;
  schedule: Record<string, unknown>;
  timezone: string;
  mode: Mode;
  session_id: string | null;
  model: string | null;
  workdir: string | null;
  worktree: boolean;
  notify_policy: NotifyPolicy;
  notify_channel: NotifyChannel;
  policy: TaskPolicy;
  policy_text: string;
  enabled: boolean;
  deleted: boolean;
  next_run: number | null;
  next_run_local: string | null;
  last_run: number | null;
  last_run_local: string | null;
  last_status: string | null;
  last_error: string | null;
  missed_count: number;
  deferrals: number;
}

export interface RunRecord {
  run_id: string;
  task_id: string;
  task_name: string;
  status: string;
  trigger: string;
  started_at: number;
  finished_at: number | null;
  duration_ms: number | null;
  session_id: string | null;
  missed: number;
  evidence: string[];
  output: string;
  output_truncated: boolean;
  output_length: number;
  error: string | null;
  started_local: string | null;
  finished_local: string | null;
}

export interface ExecutorStatus {
  mode: "agent" | "event";
  llm_ready: boolean;
  provider: string;
}

export interface ScheduleMeta {
  success: boolean;
  executor: ExecutorStatus;
  kinds: Choice[];
  modes: Choice[];
  notify_policies: Choice[];
  notify_channels: Choice[];
  statuses: string[];
  policies_ok: string[];
}

export interface TaskListResponse {
  success: boolean;
  tasks: ScheduleTask[];
  count: number;
  server_time: number;
}

export interface TaskDetailResponse {
  success: boolean;
  task: ScheduleTask;
  runs: RunRecord[];
}

export interface RunNowResponse {
  success: boolean;
  run: RunRecord | null;
  task: ScheduleTask;
  error?: string;
  code?: string;
}

export interface ErrorResponse {
  success: false;
  error: string;
  code?: string;
  allowed?: string[];
}

export const SCHEDULE_ACTIONS = ["meta","list","get","runs","create","update","control","run_now"] as const;
export const SCHEDULE_BASE_PATH = "/api/features/schedule";

export const ROUTES = [
  {
    "method": "POST",
    "path": "/api/e2e/exec/{module}/{action}",
    "operationId": "e2e_exec_api_e2e_exec__module___action__post",
    "summary": "E2E Exec"
  },
  {
    "method": "GET",
    "path": "/api/e2e/info",
    "operationId": "e2e_info_api_e2e_info_get",
    "summary": "E2E Info"
  },
  {
    "method": "POST",
    "path": "/api/features/{module}/{action}",
    "operationId": "features_api_api_features__module___action__post",
    "summary": "Features Api"
  },
  {
    "method": "GET",
    "path": "/health",
    "operationId": "health_check_health_get",
    "summary": "Health Check"
  },
  {
    "method": "GET",
    "path": "/healthz",
    "operationId": "liveness_probe_healthz_get",
    "summary": "Liveness Probe"
  },
  {
    "method": "GET",
    "path": "/readyz",
    "operationId": "readiness_probe_readyz_get",
    "summary": "Readiness Probe"
  },
  {
    "method": "POST",
    "path": "/sensor/data",
    "operationId": "post_sensor_data_sensor_data_post",
    "summary": "Post Sensor Data"
  }
] as const;
