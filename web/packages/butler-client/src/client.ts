/**
 * Butler 前端客户端 —— 只依赖 fetch，没有运行时第三方包。
 *
 * 后端只有一个泛化入口：POST /api/features/{module}/{action}，
 * 这里把它包成有类型的方法，模块与动作名由 contract.json 生成的常量约束。
 */
import {
  SCHEDULE_BASE_PATH,
  type ErrorResponse,
  type RunNowResponse,
  type ScheduleMeta,
  type ScheduleTask,
  type TaskDetailResponse,
  type TaskListResponse,
} from "./generated";

export * from "./generated";

export interface ClientOptions {
  /** 网关地址，默认同源（控制台由 FastAPI 直接托管时不用填）。 */
  baseUrl?: string;
  /** Bearer token；网关开启鉴权时需要。 */
  token?: string;
  fetchImpl?: typeof fetch;
}

export class ButlerApiError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ButlerApiError";
    this.status = status;
    this.code = code;
  }
}

export interface CreateTaskInput {
  name: string;
  prompt: string;
  kind: string;
  at?: string;
  minutes?: number;
  hours?: number;
  weekdays?: number[];
  day?: number;
  expr?: string;
  timezone?: string;
  mode?: string;
  session_id?: string;
  notify_policy?: string;
  notify_channel?: string;
  description?: string;
}

export function createButlerClient(options: ClientOptions = {}) {
  const baseUrl = (options.baseUrl ?? "").replace(/\/+$/, "");
  const doFetch = options.fetchImpl ?? fetch;

  async function post<T>(path: string, payload: Record<string, unknown>): Promise<T> {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (options.token) {
      headers.Authorization = `Bearer ${options.token}`;
    }
    const response = await doFetch(`${baseUrl}${path}`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    const text = await response.text();
    let body: unknown = null;
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        throw new ButlerApiError(`响应不是 JSON（HTTP ${response.status}）`, response.status);
      }
    }
    if (!response.ok) {
      const err = (body ?? {}) as Partial<ErrorResponse>;
      throw new ButlerApiError(err.error ?? `HTTP ${response.status}`, response.status, err.code);
    }
    const data = body as T & Partial<ErrorResponse>;
    if (data && data.success === false) {
      throw new ButlerApiError(data.error ?? "请求失败", response.status, data.code);
    }
    return data as T;
  }

  const schedule = (action: string) => `${SCHEDULE_BASE_PATH}/${action}`;

  return {
    baseUrl,

    /** 表单枚举：计划类型、运行模式、通知偏好、通道。 */
    meta: () => post<ScheduleMeta>(schedule("meta"), {}),

    /** 任务列表（默认不含已删除）。 */
    listTasks: (includeDeleted = false) =>
      post<TaskListResponse>(schedule("list"), { include_deleted: includeDeleted }),

    /** 单个任务 + 最近运行。 */
    getTask: (taskId: string, limit = 20) =>
      post<TaskDetailResponse>(schedule("get"), { task_id: taskId, limit }),

    /** 只要运行记录。 */
    getRuns: (taskId: string, limit = 20) =>
      post<TaskDetailResponse>(schedule("runs"), { task_id: taskId, limit }),

    /** 新建任务；参数拼装规则与 Agent 工具一致（见 Python payload_from_args）。 */
    createTask: (input: CreateTaskInput) =>
      post<{ success: boolean; task: ScheduleTask }>(schedule("create"), { ...input }),

    /** 改指令 / 时间 / 模式 / 通知。 */
    updateTask: (taskId: string, patch: Partial<CreateTaskInput>) =>
      post<{ success: boolean; task: ScheduleTask; changed: string[] }>(schedule("update"), {
        task_id: taskId,
        ...patch,
      }),

    /** 暂停 / 恢复 / 删除（软删除，运行记录保留）。 */
    control: (taskId: string, action: "pause" | "resume" | "delete") =>
      post<{ success: boolean; task: ScheduleTask }>(schedule("control"), {
        task_id: taskId,
        action,
      }),

    /** 立即执行一次 —— 真实执行，与自动触发同副作用。 */
    runNow: (taskId: string) => post<RunNowResponse>(schedule("run_now"), { task_id: taskId }),
  };
}

export type ButlerClient = ReturnType<typeof createButlerClient>;
