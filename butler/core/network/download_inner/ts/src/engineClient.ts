/**
 * 引擎客户端：把 Go 引擎的回环控制面包装成协议层眼里的"任务源"。
 *
 * 分工要点：
 *  - Go 侧负责字节、磁盘、状态机、白名单校验；
 *  - TS 侧负责协议（MDXP）、参数与回包校验、CLI。
 * 所以这里只做三件事：发请求、把错误变成能看懂的异常、用官方 MdxpTaskSchema 卡住形状。
 */
import { MdxpTaskSchema, StatsResultSchema, TaskListResultSchema } from '@motrix/mdxp';

export interface EngineTaskInput {
  saveDir: string;
  uri: string;
  filename?: string;
  headers?: Record<string, string>;
  connections?: number;
  maxRate?: number;
}

export type EngineTask = Record<string, unknown>;

export interface TaskSource {
  add(input: EngineTaskInput): Promise<EngineTask>;
  get(taskId: string): Promise<EngineTask>;
  list(status: string | undefined, limit: number, offset: number): Promise<{ tasks: EngineTask[]; total: number }>;
  pause(taskId: string): Promise<void>;
  resume(taskId: string): Promise<void>;
  remove(taskId: string, deleteFiles: boolean): Promise<void>;
  stats(): Promise<Record<string, number>>;
  health(): Promise<boolean>;
}

export class EngineError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export class EngineClient implements TaskSource {
  private readonly base: string;

  constructor(
    addr: string,
    private readonly token = '',
  ) {
    this.base = /^https?:\/\//.test(addr) ? addr.replace(/\/$/, '') : `http://${addr}`;
  }

  private async call(method: string, path: string, body?: unknown): Promise<unknown> {
    const res = await fetch(`${this.base}${path}`, {
      method,
      headers: {
        'content-type': 'application/json',
        ...(this.token ? { authorization: `Bearer ${this.token}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await res.text();
    let payload: unknown = undefined;
    try {
      payload = text ? JSON.parse(text) : undefined;
    } catch {
      throw new EngineError(res.status, `引擎返回非 JSON（${res.status}）：${text.slice(0, 120)}`);
    }
    if (!res.ok) {
      const msg = (payload as { error?: string } | undefined)?.error ?? text.slice(0, 200);
      throw new EngineError(res.status, msg);
    }
    return payload;
  }

  async health(): Promise<boolean> {
    try {
      const res = await fetch(`${this.base}/healthz`, {
        headers: this.token ? { authorization: `Bearer ${this.token}` } : {},
      });
      return res.ok;
    } catch {
      return false;
    }
  }

  async add(input: EngineTaskInput): Promise<EngineTask> {
    const raw = await this.call('POST', '/tasks', {
      uris: [input.uri],
      saveDir: input.saveDir,
      filename: input.filename,
      headers: input.headers,
      connections: input.connections,
      maxRate: input.maxRate,
    });
    return this.checkTask(raw);
  }

  async get(taskId: string): Promise<EngineTask> {
    return this.checkTask(await this.call('GET', `/tasks/${encodeURIComponent(taskId)}`));
  }

  async list(status: string | undefined, limit: number, offset: number): Promise<{ tasks: EngineTask[]; total: number }> {
    const q = new URLSearchParams();
    if (status) q.set('status', status);
    q.set('limit', String(limit));
    q.set('offset', String(offset));
    const raw = await this.call('GET', `/tasks?${q.toString()}`);
    const parsed = TaskListResultSchema.safeParse(raw);
    if (!parsed.success) throw new EngineError(500, `task/list 回包不合官方 schema：${parsed.error.message}`);
    return parsed.data as unknown as { tasks: EngineTask[]; total: number };
  }

  async pause(taskId: string): Promise<void> {
    await this.call('POST', `/tasks/${encodeURIComponent(taskId)}/pause`);
  }

  async resume(taskId: string): Promise<void> {
    await this.call('POST', `/tasks/${encodeURIComponent(taskId)}/resume`);
  }

  async remove(taskId: string, deleteFiles: boolean): Promise<void> {
    await this.call('DELETE', `/tasks/${encodeURIComponent(taskId)}?deleteFiles=${deleteFiles ? 1 : 0}`);
  }

  /** 引擎已按官方 StatsResult 形状输出，这里只做校验。 */
  async stats(): Promise<Record<string, number>> {
    const raw = await this.call('GET', '/stats');
    const parsed = StatsResultSchema.safeParse(raw);
    if (!parsed.success) throw new EngineError(500, `stats 回包不合官方 schema：${parsed.error.message}`);
    return parsed.data as Record<string, number>;
  }

  private checkTask(raw: unknown): EngineTask {
    const parsed = MdxpTaskSchema.safeParse(raw);
    if (!parsed.success) throw new EngineError(500, `任务回包不合官方 MdxpTask 契约：${parsed.error.message}`);
    return parsed.data as unknown as EngineTask;
  }
}
