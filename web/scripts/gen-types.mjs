/**
 * 由 web/contract.json 生成 TS 类型与常量。
 *
 * 唯一的字段来源是 Python：butler/core/schedule_api.py 的 TASK_VIEW_FIELDS /
 * RUN_VIEW_FIELDS。改完 Python 后运行：
 *
 *     python3 scripts/export_web_contract.py
 *     cd web && pnpm gen
 *
 * 手改 generated.ts 会在下次生成时被覆盖；要加字段请改 Python。
 */
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");
const contract = JSON.parse(readFileSync(resolve(root, "contract.json"), "utf8"));

const union = (items) => items.map((item) => `"${item.value}"`).join(" | ");
const fields = (map) =>
  Object.entries(map)
    .map(([name, type]) => `  ${name}: ${type};`)
    .join("\n");

const schedule = contract.schedule;

const out = `/**
 * AUTO-GENERATED — 由 web/scripts/gen-types.mjs 从 web/contract.json 生成。
 * 字段来源：${contract.source}
 * 不要手改；改 Python 的字段表后重新导出契约再生成。
 */

export type Mode = ${union(schedule.modes)};
export type NotifyPolicy = ${union(schedule.policies)};
export type NotifyChannel = ${union(schedule.channels)};
export type ScheduleKind = ${union(schedule.kinds)};

export interface Choice {
  value: string;
  label: string;
  needs?: string[];
}

export interface TaskPolicy {
${fields(schedule.task_policy_fields)}
}

export interface ScheduleTask {
${fields(schedule.task_fields)}
}

export interface RunRecord {
${fields(schedule.run_fields)}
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

export const SCHEDULE_ACTIONS = ${JSON.stringify(schedule.actions)} as const;
export const SCHEDULE_BASE_PATH = ${JSON.stringify(schedule.base_path)};

export const ROUTES = ${JSON.stringify(contract.routes, null, 2)} as const;
`;

const target = resolve(root, "packages/butler-client/src/generated.ts");
writeFileSync(target, out, "utf8");
console.log(`generated ${target} (${Object.keys(schedule.task_fields).length} task fields, ${Object.keys(schedule.run_fields).length} run fields)`);
