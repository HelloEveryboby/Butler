/**
 * 协议层测试：MDXP = JSON-RPC 2.0 over unary `POST /mdxp`。
 *
 * 这里用一个内存里的 FakeSource 顶替 Go 引擎，专门验证"协议对不对"——
 * 参数名（taskId 而不是 id）、回包形状、错误码、会话隔离、body 上限。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import {
  DownloadAddResultSchema,
  InitializeResultSchema,
  StatsResultSchema,
  TaskGetResultSchema,
  TaskListResultSchema,
} from '@motrix/mdxp';

import type { EngineTask, EngineTaskInput, TaskSource } from '../src/engineClient.js';
import { CODES, MAX_BODY_BYTES, MdxpServer } from '../src/mdxp.js';

const INIT = {
  protocolVersion: '1.0',
  client: { kind: 'cli', name: 'test', version: '0.0.1', locale: 'zh-CN', pid: 1, host: 'ci' },
  capabilities: {},
  adapters: [],
};

function makeTask(id: string, over: Partial<Record<string, unknown>> = {}): EngineTask {
  return {
    id,
    type: 'http',
    name: `${id}.bin`,
    status: 'downloading',
    progress: 12.5,
    bytesDone: 1024,
    bytesTotal: 8192,
    speedBps: 256,
    etaSec: 28,
    saveDir: '/tmp/dl',
    error: null,
    createdAt: 1_800_000_000_000,
    finishedAt: 0,
    finalPath: '',
    ...over,
  };
}

class FakeSource implements TaskSource {
  tasks = new Map<string, EngineTask>([['t1', makeTask('t1')]]);
  calls: string[] = [];

  async add(input: EngineTaskInput): Promise<EngineTask> {
    this.calls.push(`add:${input.uri}`);
    if (input.uri.includes('fail')) throw new Error('saveDir 不在白名单内');
    const id = `t${this.tasks.size + 1}`;
    const t = makeTask(id, { name: input.filename ?? 'x.bin', saveDir: input.saveDir, status: 'queued', progress: 0 });
    this.tasks.set(id, t);
    return t;
  }
  async get(taskId: string): Promise<EngineTask> {
    this.calls.push(`get:${taskId}`);
    const t = this.tasks.get(taskId);
    if (!t) throw new Error(`task not found: ${taskId}`);
    return t;
  }
  async list(status: string | undefined, limit: number, offset: number): Promise<{ tasks: EngineTask[]; total: number }> {
    const all = [...this.tasks.values()].filter((t) => !status || t.status === status);
    return { tasks: all.slice(offset, offset + limit), total: all.length };
  }
  async pause(taskId: string): Promise<void> {
    this.calls.push(`pause:${taskId}`);
  }
  async resume(taskId: string): Promise<void> {
    this.calls.push(`resume:${taskId}`);
  }
  async remove(taskId: string, deleteFiles: boolean): Promise<void> {
    this.calls.push(`remove:${taskId}:${deleteFiles}`);
    this.tasks.delete(taskId);
  }
  async stats(): Promise<Record<string, number>> {
    return { totalDownloadSpeed: 1024, totalUploadSpeed: 0, activeTasks: 1, waitingTasks: 0, stoppedTasks: 2 };
  }
  async health(): Promise<boolean> {
    return true;
  }
}

const rig = (): { srv: MdxpServer; src: FakeSource } => {
  const src = new FakeSource();
  return { srv: new MdxpServer(src), src };
};

const handshake = async (srv: MdxpServer, session = 'a'): Promise<void> => {
  const r = await srv.dispatch({ jsonrpc: '2.0', id: 1, method: 'motrix/initialize', params: INIT }, session);
  assert.equal(InitializeResultSchema.safeParse(r.result).success, true);
};

test('未握手 -32600，握手后同会话放行，跨会话不沾光', async () => {
  const { srv } = rig();
  const before = await srv.dispatch({ jsonrpc: '2.0', id: 1, method: 'task/list', params: {} }, 'a');
  assert.equal(before.error?.code, CODES.invalidRequest);
  await handshake(srv, 'a');
  const after = await srv.dispatch({ jsonrpc: '2.0', id: 2, method: 'task/list', params: {} }, 'a');
  assert.equal(TaskListResultSchema.safeParse(after.result).success, true);
  const other = await srv.dispatch({ jsonrpc: '2.0', id: 3, method: 'task/list', params: {} }, 'b');
  assert.equal(other.error?.code, CODES.invalidRequest);
});

test('参数用官方名 taskId：传 id 会被 -32602 拒', async () => {
  const { srv, src } = rig();
  await handshake(srv);
  const wrong = await srv.dispatch({ jsonrpc: '2.0', id: 2, method: 'task/get', params: { id: 't1' } }, 'a');
  assert.equal(wrong.error?.code, CODES.invalidParams, '官方参数名是 taskId，不是 id');
  const good = await srv.dispatch({ jsonrpc: '2.0', id: 3, method: 'task/get', params: { taskId: 't1' } }, 'a');
  assert.equal(TaskGetResultSchema.safeParse(good.result).success, true);
  assert.deepEqual(src.calls, ['get:t1']);
});

test('download/add：走 discriminated union，回包过 DownloadAddResultSchema', async () => {
  const { srv } = rig();
  await handshake(srv);
  const noKind = await srv.dispatch({ jsonrpc: '2.0', id: 2, method: 'download/add', params: { saveDir: '/tmp', uris: ['http://x/y'] } }, 'a');
  assert.equal(noKind.error?.code, CODES.invalidParams);
  const magnet = await srv.dispatch({ jsonrpc: '2.0', id: 3, method: 'download/add', params: { kind: 'magnet', saveDir: '/tmp', uri: 'magnet:?xt=1' } }, 'a');
  assert.equal(magnet.error?.code, CODES.serverError, 'magnet 明确说不支持，而不是假装排队');
  const okRes = await srv.dispatch(
    { jsonrpc: '2.0', id: 4, method: 'download/add', params: { kind: 'url', saveDir: '/tmp/dl', uris: ['http://x/y.bin'] } },
    'a',
  );
  assert.equal(DownloadAddResultSchema.safeParse(okRes.result).success, true);
  const shortKey = await srv.dispatch(
    {
      jsonrpc: '2.0',
      id: 5,
      method: 'download/add',
      params: { kind: 'url', saveDir: '/tmp/dl', uris: ['http://x/y.bin'], idempotencyKey: 'k1' },
    },
    'a',
  );
  assert.equal(shortKey.error?.code, CODES.invalidParams, '幂等键 <8 字符由官方 schema 挡掉');
});

test('引擎报错原样透出为 -32000，前端能看见原因', async () => {
  const { srv } = rig();
  await handshake(srv);
  const r = await srv.dispatch(
    { jsonrpc: '2.0', id: 2, method: 'download/add', params: { kind: 'url', saveDir: '/tmp/dl', uris: ['http://x/fail.bin'] } },
    'a',
  );
  assert.equal(r.error?.code, CODES.serverError);
  assert.match(r.error!.message, /白名单/);
});

test('未知方法与明确未实现的方法都回 -32601', async () => {
  const { srv } = rig();
  await handshake(srv);
  for (const m of ['nope/nothing', 'task/reveal', 'url/probe', 'download/handoff/prepare']) {
    const r = await srv.dispatch({ jsonrpc: '2.0', id: 9, method: m, params: {} }, 'a');
    assert.equal(r.error?.code, CODES.methodNotFound, `${m} 应回 -32601`);
  }
});

test('stats/get、task/pause 回包形状合规', async () => {
  const { srv, src } = rig();
  await handshake(srv);
  const st = await srv.dispatch({ jsonrpc: '2.0', id: 2, method: 'stats/get', params: {} }, 'a');
  assert.equal(StatsResultSchema.safeParse(st.result).success, true);
  const p = await srv.dispatch({ jsonrpc: '2.0', id: 3, method: 'task/pause', params: { taskId: 't1' } }, 'a');
  assert.deepEqual(p.result, { ok: true });
  assert.deepEqual(src.calls, ['pause:t1']);
});

test('HTTP 层：healthz、methods、body 超限、notification 204、404', async () => {
  const { srv } = rig();
  const server = http.createServer((req, res) => void srv.handler(req, res));
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  const port = (server.address() as { port: number }).port;
  const base = `http://127.0.0.1:${port}`;
  try {
    assert.equal(await (await fetch(`${base}/healthz`)).text(), 'ok');
    const m = (await (await fetch(`${base}/methods`)).json()) as { methods: string[] };
    assert.ok(m.methods.includes('download/add') && m.methods.includes('stats/get'));
    assert.equal((await fetch(`${base}/nope`)).status, 404);

    const over = await fetch(`${base}/mdxp`, { method: 'POST', body: 'x'.repeat(MAX_BODY_BYTES + 1) });
    const body = (await over.json()) as { error: { code: number } };
    assert.equal(body.error.code, CODES.invalidRequest);

    const notify = await fetch(`${base}/mdxp`, {
      method: 'POST',
      headers: { 'x-mdxt-session': 'n1' },
      body: JSON.stringify({ jsonrpc: '2.0', method: 'system/ping', params: {} }),
    });
    assert.equal(notify.status, 204);
  } finally {
    server.close();
  }
});
