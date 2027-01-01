/**
 * MDXP 协议层：JSON-RPC 2.0 over unary `POST /mdxp`。
 *
 * 这一层是 TS 的全部职责：参数/回包都过官方 @motrix/mdxp 的 Zod schema，
 * 任务本身交给 Go 引擎（TaskSource），所以这里没有一行下载逻辑。
 *
 * 三条硬约定：
 *  1. `motrix/initialize` 必须是每个会话的第一条消息；
 *  2. 未知/未实现方法回 -32601，不做"成功但什么也没干"；
 *  3. notification（无 id）不回包。
 */
import http from 'node:http';
import {
  DownloadAddParamsSchema,
  DownloadAddResultSchema,
  DownloadCancelParamsSchema,
  DownloadCancelResultSchema,
  InitializeParamsSchema,
  InitializeResultSchema,
  OkResultSchema,
  StatsGetParamsSchema,
  StatsResultSchema,
  TaskGetParamsSchema,
  TaskGetResultSchema,
  TaskListParamsSchema,
  TaskListResultSchema,
  TaskPauseParamsSchema,
  TaskRemoveParamsSchema,
  TaskResumeParamsSchema,
} from '@motrix/mdxp';
import type { TaskSource } from './engineClient.js';

export const PROTOCOL_VERSION = '1.0';
export const MAX_BODY_BYTES = 256 * 1024;

export const CODES = {
  parse: -32700,
  invalidRequest: -32600,
  methodNotFound: -32601,
  invalidParams: -32602,
  serverError: -32000,
  unauthorized: -32001,
} as const;

interface RpcRequest {
  jsonrpc?: string;
  id?: unknown;
  method?: string;
  params?: unknown;
}

interface RpcError {
  code: number;
  message: string;
}

export interface RpcResponse {
  jsonrpc: '2.0';
  id?: unknown;
  result?: unknown;
  error?: RpcError;
}

export const METHODS = [
  'motrix/initialize',
  'system/ping',
  'download/add',
  'download/cancel',
  'task/get',
  'task/list',
  'task/pause',
  'task/resume',
  'task/remove',
  'stats/get',
] as const;

/** 明确不实现的方法：依赖客户端在场（probe/resolve）或壳层能力（reveal/submit/formats）。 */
const NOT_IMPLEMENTED = new Set([
  'task/reveal',
  'download/submit',
  'media/formats',
  'url/probe',
  'url/resolve',
  'download/directories',
  'download/handoff/prepare',
  'download/handoff/commit',
  'download/handoff/status',
  'download/handoff/abort',
  'engine/status',
]);

export class MdxpServer {
  /** 会话级握手状态：unary POST 没有长连接，用 `x-mdxt-session` 头区分（缺省 __default__）。 */
  private readonly sessions = new Set<string>();

  constructor(
    private readonly source: TaskSource,
    private readonly token = '',
  ) {}

  /** 单条请求分派；独立出来便于直接单测。 */
  async dispatch(req: RpcRequest, session = '__default__'): Promise<RpcResponse> {
    const id = req.id;
    const fail = (code: number, message: string): RpcResponse => ({ jsonrpc: '2.0', id, error: { code, message } });
    const ok = (result: unknown): RpcResponse => ({ jsonrpc: '2.0', id, result });

    if (req.jsonrpc !== '2.0') return fail(CODES.invalidRequest, 'jsonrpc must be "2.0"');
    if (!req.method) return fail(CODES.invalidRequest, 'method required');
    if (req.method !== 'motrix/initialize' && !this.sessions.has(session)) {
      return fail(CODES.invalidRequest, 'motrix/initialize must be the first message of a session');
    }

    switch (req.method) {
      case 'motrix/initialize': {
        const parsed = InitializeParamsSchema.safeParse(req.params ?? {});
        if (!parsed.success) return fail(CODES.invalidParams, `bad initialize params: ${parsed.error.message}`);
        this.sessions.add(session);
        const result = {
          protocolVersion: PROTOCOL_VERSION,
          server: { name: 'motrix-engine-hybrid', version: '0.1.0', runtime: 'server' as const },
          capabilities: {
            ffmpegAvailable: false,
            selectionKinds: ['direct' as const],
            progress: true,
            cancellation: true,
          },
          serverAdapters: [],
        };
        const check = InitializeResultSchema.safeParse(result);
        if (!check.success) return fail(CODES.serverError, `initialize 回包不合 schema: ${check.error.message}`);
        return ok(check.data);
      }

      case 'system/ping':
        return ok({ pong: true, at: Date.now() });

      case 'download/add': {
        const parsed = DownloadAddParamsSchema.safeParse(req.params ?? {});
        if (!parsed.success) return fail(CODES.invalidParams, `bad params: ${parsed.error.message}`);
        const p = parsed.data as Record<string, unknown> & { kind: string };
        if (p.kind !== 'url') {
          return fail(CODES.serverError, `${p.kind} 引擎未实现（本内核只做直链 HTTP/FTP）`);
        }
        const uris = p.uris as string[] | undefined;
        if (!uris || uris.length === 0) return fail(CODES.invalidParams, 'uris 不能为空');
        try {
          const task = await this.source.add({
            uri: uris[0]!,
            saveDir: String(p.saveDir ?? ''),
            filename: p.filename as string | undefined,
            headers: p.headers as Record<string, string> | undefined,
            connections: p.connections as number | undefined,
            maxRate: 0,
          });
          const check = DownloadAddResultSchema.safeParse(task);
          if (!check.success) return fail(CODES.serverError, `download/add 回包不合 schema: ${check.error.message}`);
          return ok(check.data);
        } catch (err) {
          return fail(CODES.serverError, (err as Error).message);
        }
      }

      case 'download/cancel': {
        const parsed = DownloadCancelParamsSchema.safeParse(req.params ?? {});
        if (!parsed.success) return fail(CODES.invalidParams, `bad params: ${parsed.error.message}`);
        const { taskId } = parsed.data as { taskId: string };
        try {
          await this.source.remove(taskId, false);
          const result = DownloadCancelResultSchema.parse({ ok: true });
          return ok(result);
        } catch (err) {
          return fail(CODES.serverError, (err as Error).message);
        }
      }

      case 'task/remove': {
        const parsed = TaskRemoveParamsSchema.safeParse(req.params ?? {});
        if (!parsed.success) return fail(CODES.invalidParams, `bad params: ${parsed.error.message}`);
        const { taskId, deleteFiles } = parsed.data as { taskId: string; deleteFiles?: boolean };
        try {
          await this.source.remove(taskId, deleteFiles === true);
          return ok(OkResultSchema.parse({ ok: true }));
        } catch (err) {
          return fail(CODES.serverError, (err as Error).message);
        }
      }

      case 'task/pause':
      case 'task/resume': {
        const schema = req.method === 'task/pause' ? TaskPauseParamsSchema : TaskResumeParamsSchema;
        const parsed = schema.safeParse(req.params ?? {});
        if (!parsed.success) return fail(CODES.invalidParams, `bad params: ${parsed.error.message}`);
        const { taskId } = parsed.data as { taskId: string };
        try {
          if (req.method === 'task/pause') await this.source.pause(taskId);
          else await this.source.resume(taskId);
          return ok(OkResultSchema.parse({ ok: true }));
        } catch (err) {
          return fail(CODES.serverError, (err as Error).message);
        }
      }

      case 'task/get': {
        const parsed = TaskGetParamsSchema.safeParse(req.params ?? {});
        if (!parsed.success) return fail(CODES.invalidParams, `bad params: ${parsed.error.message}`);
        const { taskId } = parsed.data as { taskId: string };
        try {
          const task = await this.source.get(taskId);
          const result = TaskGetResultSchema.parse({ task });
          return ok(result);
        } catch (err) {
          return fail(CODES.serverError, (err as Error).message);
        }
      }

      case 'task/list': {
        const parsed = TaskListParamsSchema.safeParse(req.params ?? {});
        if (!parsed.success) return fail(CODES.invalidParams, `bad params: ${parsed.error.message}`);
        const { status, limit, offset } = parsed.data as { status?: string; limit?: number; offset?: number };
        try {
          const result = await this.source.list(status, Math.min(limit ?? 100, 500), offset ?? 0);
          const check = TaskListResultSchema.safeParse(result);
          if (!check.success) return fail(CODES.serverError, `task/list 回包不合 schema: ${check.error.message}`);
          return ok(check.data);
        } catch (err) {
          return fail(CODES.serverError, (err as Error).message);
        }
      }

      case 'stats/get': {
        const parsed = StatsGetParamsSchema.safeParse(req.params ?? {});
        if (!parsed.success) return fail(CODES.invalidParams, `bad params: ${parsed.error.message}`);
        try {
          const result = await this.source.stats();
          return ok(StatsResultSchema.parse(result));
        } catch (err) {
          return fail(CODES.serverError, (err as Error).message);
        }
      }
    }

    if (NOT_IMPLEMENTED.has(req.method)) {
      return fail(CODES.methodNotFound, `method not implemented in this build: ${req.method}`);
    }
    return fail(CODES.methodNotFound, `method not found: ${req.method}`);
  }

  /** HTTP 层：POST /mdxp（unary）、GET /healthz、GET /methods。 */
  handler = async (req: http.IncomingMessage, res: http.ServerResponse): Promise<void> => {
    const url = req.url ?? '/';
    if (url === '/healthz') {
      res.writeHead(200).end('ok');
      return;
    }
    if (url === '/methods') {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ protocol: PROTOCOL_VERSION, methods: METHODS }));
      return;
    }
    if (url !== '/mdxp' || req.method !== 'POST') {
      res.writeHead(404, { 'content-type': 'text/plain' }).end('not found');
      return;
    }
    if (this.token && req.headers.authorization !== `Bearer ${this.token}`) {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', error: { code: CODES.unauthorized, message: 'bad token' } }));
      return;
    }

    const chunks: Buffer[] = [];
    let size = 0;
    for await (const chunk of req) {
      size += (chunk as Buffer).length;
      if (size > MAX_BODY_BYTES) {
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(JSON.stringify({ jsonrpc: '2.0', error: { code: CODES.invalidRequest, message: 'body exceeds 256 KiB' } }));
        return;
      }
      chunks.push(chunk as Buffer);
    }

    let payload: RpcRequest;
    try {
      payload = JSON.parse(Buffer.concat(chunks).toString('utf8')) as RpcRequest;
    } catch {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', error: { code: CODES.parse, message: 'invalid json' } }));
      return;
    }

    const header = req.headers['x-mdxt-session'];
    const session = typeof header === 'string' && header ? header : '__default__';
    const out = await this.dispatch(payload, session);
    if (payload.id === undefined) {
      res.writeHead(204).end();
      return;
    }
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify(out));
  };
}
