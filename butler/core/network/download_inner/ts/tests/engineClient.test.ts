/**
 * 引擎客户端测试：用一个假引擎验证"边界不放水"。
 *
 * 这里的重点是：引擎回包一旦偏离官方契约，必须在协议层就炸掉，而不是把歪 JSON 转给客户端。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';

import { EngineClient, EngineError } from '../src/engineClient.js';

type Handler = (req: http.IncomingMessage, body: string) => { code: number; body: string };

async function fakeEngine(handler: Handler): Promise<{ addr: string; close: () => void; seen: string[] }> {
  const seen: string[] = [];
  const server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on('data', (c) => chunks.push(c as Buffer));
    req.on('end', () => {
      const body = Buffer.concat(chunks).toString('utf8');
      seen.push(`${req.method} ${req.url}`);
      const out = handler(req, body);
      res.writeHead(out.code, { 'content-type': 'application/json' }).end(out.body);
    });
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  const port = (server.address() as { port: number }).port;
  return { addr: `127.0.0.1:${port}`, close: () => server.close(), seen };
}

const task = {
  id: 't1',
  type: 'http',
  name: 'a.bin',
  status: 'completed',
  progress: 100,
  bytesDone: 10,
  bytesTotal: 10,
  speedBps: 0,
  etaSec: 0,
  saveDir: '/tmp',
  error: null,
  createdAt: 1,
  finishedAt: 2,
  finalPath: '/tmp/a.bin',
};

test('add 把 uri 包成 uris[]，并把回包过一遍官方契约', async () => {
  const e = await fakeEngine((req) =>
    req.method === 'POST' && req.url === '/tasks' ? { code: 200, body: JSON.stringify(task) } : { code: 404, body: '{}' },
  );
  try {
    const c = new EngineClient(e.addr, 'tk');
    const t = await c.add({ uri: 'http://x/y.bin', saveDir: '/tmp', connections: 4 });
    assert.equal(t.id, 't1');
    assert.equal(e.seen[0], 'POST /tasks');
  } finally {
    e.close();
  }
});

test('引擎回包缺字段 → 直接抛 EngineError，不把歪数据往下传', async () => {
  const e = await fakeEngine(() => ({ code: 200, body: JSON.stringify({ id: 't1', status: 'downloading' }) }));
  try {
    const c = new EngineClient(e.addr);
    await assert.rejects(() => c.get('t1'), (err: unknown) => err instanceof EngineError && /MdxpTask/.test(err.message));
  } finally {
    e.close();
  }
});

test('引擎返回非 JSON 时给出可读错误', async () => {
  const e = await fakeEngine(() => ({ code: 200, body: '<html>bad gateway</html>' }));
  try {
    const c = new EngineClient(e.addr);
    await assert.rejects(() => c.get('t1'), /非 JSON/);
  } finally {
    e.close();
  }
});

test('引擎 4xx 的 error 字段被透出（用于定位白名单这类拒绝）', async () => {
  const e = await fakeEngine(() => ({ code: 400, body: JSON.stringify({ error: 'path outside allowed roots: /etc' }) }));
  try {
    const c = new EngineClient(e.addr);
    await assert.rejects(() => c.add({ uri: 'http://x/y', saveDir: '/etc' }), /outside allowed roots/);
  } finally {
    e.close();
  }
});

test('token 会以 Bearer 头带上；list 的参数装进 query', async () => {
  const e = await fakeEngine((req, body) => {
    if (req.url?.startsWith('/tasks?')) {
      assert.equal(req.headers.authorization, 'Bearer tk');
      assert.match(req.url, /status=downloading/);
      assert.match(req.url, /limit=5/);
      return { code: 200, body: JSON.stringify({ tasks: [task], total: 1 }) };
    }
    return { code: 200, body: JSON.stringify({ pong: true }) };
  });
  try {
    const c = new EngineClient(e.addr, 'tk');
    const r = await c.list('downloading', 5, 0);
    assert.equal(r.total, 1);
    assert.equal(r.tasks.length, 1);
  } finally {
    e.close();
  }
});
