#!/usr/bin/env node
/**
 * 命令行：一个进程里起两件事——Go 引擎（子进程）+ MDXP 协议服务（本进程）。
 *
 *   dl-ts serve --engine-bin <path> --addr 127.0.0.1:18179 --engine-addr 127.0.0.1:18178 \
 *               --data ~/.motrix-engine --root ~/Downloads
 *
 * 客户端命令与官方 @motrix/cli 同语义：自己不下载，只把任务交给服务端。
 */
import http from 'node:http';
import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { EngineClient } from './engineClient.js';
import { METHODS, MdxpServer } from './mdxp.js';

interface Flags {
  [k: string]: string | boolean;
}

const VALUE_FLAGS = new Set([
  'addr', 'engine-addr', 'engine-bin', 'data', 'root', 'token', 'concurrency',
  'save-dir', 'filename', 'connections', 'max-rate', 'status', 'limit', 'offset', 'id',
]);

/** 手写解析：Go 的 flag 遇首个位置参数即停的坑，这里不重犯。 */
function parseArgs(argv: string[]): { flags: Flags; pos: string[] } {
  const flags: Flags = {};
  const pos: string[] = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]!;
    if (a.startsWith('--')) {
      const eq = a.indexOf('=');
      const key = eq > 0 ? a.slice(2, eq) : a.slice(2);
      if (eq > 0) flags[key] = a.slice(eq + 1);
      else if (VALUE_FLAGS.has(key)) flags[key] = argv[++i] ?? '';
      else flags[key] = true;
    } else {
      pos.push(a);
    }
  }
  return { flags, pos };
}

const str = (v: string | boolean | undefined, d = ''): string => (typeof v === 'string' ? v : d);
const num = (v: string | boolean | undefined, d: number): number =>
  typeof v === 'string' && v !== '' && !Number.isNaN(Number(v)) ? Number(v) : d;

function main(): void {
  const [, , cmd, ...rest] = process.argv;
  const { flags, pos } = parseArgs(rest);
  if (!cmd || cmd === 'help' || cmd === '--help') {
    process.stdout.write(usage());
    return;
  }
  if (cmd === 'serve') {
    void serve(flags);
    return;
  }
  void client(cmd, flags, pos);
}

function usage(): string {
  return `motrix-engine：Go 引擎 + TypeScript 协议层

  serve    起引擎（可选）与 MDXP 服务
  add <url> --save-dir <dir> [--connections 8] [--filename x]
  list [--status downloading] [--limit 20]      get <taskId>
  pause <taskId> | resume <taskId> | rm <taskId> [--delete-files]
  stats | watch [--id <taskId>] | methods
`;
}

/** 默认到仓库里的构建产物找引擎，其次找 PATH。 */
function defaultEngineBin(): string {
  const here = path.dirname(fileURLToPath(import.meta.url));
  for (const p of [path.join(here, '..', '..', 'go', 'engine'), path.join(here, '..', 'go', 'engine')]) {
    if (fs.existsSync(p)) return p;
  }
  return 'motrix-engine';
}

async function serve(flags: Flags): Promise<void> {
  const addr = str(flags.addr, '127.0.0.1:18179');
  const engineAddr = str(flags['engine-addr'], '127.0.0.1:18178');
  const token = str(flags.token);
  const dataDir = str(flags.data, path.join(os.homedir(), '.motrix-engine'));
  const roots = str(flags.root, path.join(os.homedir(), 'Downloads'));
  const concurrency = num(flags.concurrency, 4);

  let child: ChildProcess | undefined;
  const bin = str(flags['engine-bin']);
  if (bin) {
    if (!fs.existsSync(bin)) {
      process.stderr.write(`引擎二进制不存在：${bin}\n`);
      process.exit(1);
    }
    child = spawn(
      bin,
      ['-addr', engineAddr, '-data', dataDir, '-root', roots, '-concurrency', String(concurrency), ...(token ? ['-token', token] : [])],
      { stdio: ['ignore', 'inherit', 'inherit'] },
    );
    child.on('exit', (code, sig) => {
      process.stderr.write(`引擎退出（code=${code} sig=${sig}）\n`);
      process.exit(1);
    });
  }

  const source = new EngineClient(engineAddr, token);
  for (let i = 0; i < 100; i++) {
    if (await source.health()) break;
    if (i === 99) {
      process.stderr.write(`等不到引擎 ${engineAddr} 就绪\n`);
      child?.kill();
      process.exit(1);
    }
    await new Promise((r) => setTimeout(r, 50));
  }

  const server = new MdxpServer(source, token);
  const [host, port] = [addr.split(':')[0] ?? '127.0.0.1', Number(addr.split(':')[1] ?? 18179)];
  const httpServer = http.createServer((req, res) => void server.handler(req, res));
  httpServer.on('error', (err: NodeJS.ErrnoException) => {
    process.stderr.write(
      err.code === 'EADDRINUSE' ? `端口 ${addr} 已被占用，换一个：--addr 127.0.0.1:<port>\n` : `listen ${addr} 失败: ${err.message}\n`,
    );
    child?.kill();
    process.exit(1);
  });
  httpServer.listen(port, host, () => {
    process.stdout.write(`MDXP listening on http://${addr}/mdxp（引擎 ${engineAddr}）\n`);
  });

  const shutdown = (): void => {
    httpServer.close();
    child?.kill();
    process.exit(0);
  };
  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);
}

async function client(cmd: string, flags: Flags, pos: string[]): Promise<void> {
  let base = str(flags.addr, 'http://127.0.0.1:18179').replace(/\/$/, '');
  if (!/^https?:\/\//.test(base)) base = `http://${base}`;
  const token = str(flags.token);
  const c = new RpcClient(base, token);

  switch (cmd) {
    case 'add': {
      const r = (await c.call('download/add', {
        kind: 'url',
        saveDir: str(flags['save-dir'], path.join(os.homedir(), 'Downloads')),
        uris: [pos[0] ?? ''],
        filename: str(flags.filename) || undefined,
        connections: num(flags.connections, 8),
        maxRateBps: num(flags['max-rate'], 0) || undefined,
      })) as Record<string, unknown>;
      printTask(r);
      return;
    }
    case 'list': {
      const r = (await c.call('task/list', {
        status: str(flags.status) || undefined,
        limit: num(flags.limit, 20),
        offset: num(flags.offset, 0),
      })) as { tasks: Array<Record<string, unknown>>; total: number };
      printTasks(r.tasks ?? []);
      return;
    }
    case 'get': {
      const r = (await c.call('task/get', { taskId: pos[0] })) as { task: Record<string, unknown> };
      printTask(r.task);
      return;
    }
    case 'pause':
    case 'resume':
      process.stdout.write(JSON.stringify(await c.call(`task/${cmd}`, { taskId: pos[0] })) + '\n');
      return;
    case 'rm':
      process.stdout.write(
        JSON.stringify(await c.call('task/remove', { taskId: pos[0], deleteFiles: flags['delete-files'] === true })) + '\n',
      );
      return;
    case 'stats': {
      const r = (await c.call('stats/get', {})) as Record<string, number>;
      process.stdout.write(
        `活跃 ${r.activeTasks} / 等待 ${r.waitingTasks} / 停止 ${r.stoppedTasks}，总速度 ${((r.totalDownloadSpeed ?? 0) / 1024).toFixed(1)} KiB/s\n`,
      );
      return;
    }
    case 'methods': {
      process.stdout.write(JSON.stringify({ protocol: '1.0', methods: METHODS }, null, 2) + '\n');
      return;
    }
    case 'watch': {
      await watch(c, str(flags.id));
      return;
    }
    default:
      process.stderr.write(`unknown command ${cmd}\n\n${usage()}`);
      process.exit(2);
  }
}

async function watch(c: RpcClient, id: string): Promise<void> {
  for (;;) {
    if (id) {
      const { task } = (await c.call('task/get', { taskId: id })) as { task: Record<string, unknown> };
      process.stdout.write(JSON.stringify(task) + '\n');
      if (task.status === 'completed' || task.status === 'error') return;
    } else {
      const r = (await c.call('task/list', { limit: 20 })) as { tasks: Array<Record<string, unknown>> };
      process.stdout.write(JSON.stringify(r.tasks) + '\n');
    }
    await new Promise((r) => setTimeout(r, 500));
  }
}

function printTask(t: Record<string, unknown>): void {
  process.stdout.write(JSON.stringify(t, null, 2) + '\n');
}

function printTasks(tasks: Array<Record<string, unknown>>): void {
  if (tasks.length === 0) {
    process.stdout.write('（无任务）\n');
    return;
  }
  process.stdout.write(`${'ID'.padEnd(26)} ${'TYPE'.padEnd(5)} ${'STATUS'.padEnd(12)} ${'PROGRESS'.padStart(8)}  NAME\n`);
  for (const t of tasks) {
    const pct = Number(t.progress ?? 0).toFixed(1);
    process.stdout.write(
      `${String(t.id).padEnd(26)} ${String(t.type).padEnd(5)} ${String(t.status).padEnd(12)} ${(pct + '%').padStart(8)}  ${String(t.name ?? '')}\n`,
    );
  }
}

/** 极简 JSON-RPC 客户端：每进程一个会话，先 initialize。 */
class RpcClient {
  private seq = 0;
  private ready = false;

  constructor(
    private readonly base: string,
    private readonly token: string,
  ) {}

  async call(method: string, params: unknown): Promise<unknown> {
    if (!this.ready && method !== 'motrix/initialize') {
      await this.raw('motrix/initialize', {
        protocolVersion: '1.0',
        client: { kind: 'cli', name: 'dl-ts', version: '0.1.0', locale: 'zh-CN', pid: process.pid, host: os.hostname() },
        capabilities: {},
        adapters: [],
      });
      this.ready = true;
    }
    return this.raw(method, params);
  }

  private raw(method: string, params: unknown): Promise<unknown> {
    const body = JSON.stringify({ jsonrpc: '2.0', id: ++this.seq, method, params });
    return new Promise((resolve, reject) => {
      const req = http.request(
        `${this.base}/mdxp`,
        {
          method: 'POST',
          headers: {
            'content-type': 'application/json',
            'content-length': Buffer.byteLength(body),
            ...(this.token ? { authorization: `Bearer ${this.token}` } : {}),
          },
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on('data', (c) => chunks.push(c as Buffer));
          res.on('end', () => {
            const text = Buffer.concat(chunks).toString('utf8');
            try {
              const payload = JSON.parse(text);
              if (payload.error) reject(new Error(`${payload.error.code} ${payload.error.message}`));
              else if (payload.result === undefined) reject(new Error(`unexpected reply from ${this.base}: ${text.slice(0, 200)}`));
              else resolve(payload.result);
            } catch {
              reject(new Error(`bad reply from ${this.base}: ${text.slice(0, 200)}`));
            }
          });
        },
      );
      req.on('error', reject);
      req.end(body);
    });
  }
}

main();
