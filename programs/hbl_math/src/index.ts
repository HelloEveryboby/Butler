// HBL 演示：TypeScript JSON-RPC 桥接服务，直接用 node 运行（无需编译）。
// Butler（Python）通过标准输入/输出的 JSON-RPC 行协议调用本模块。

import { createInterface } from 'node:readline';

function factorize(n: number): number[] {
  const factors: number[] = [];
  let d = 2;
  let m = n;
  while (m > 1) {
    while (m % d === 0) {
      factors.push(d);
      m /= d;
    }
    d++;
    if (d * d > m && m > 1) {
      factors.push(m);
      break;
    }
  }
  return factors;
}

function fibonacci(n: number): number {
  let a = 0;
  let b = 1;
  for (let i = 0; i < n; i++) {
    [a, b] = [b, a + b];
  }
  return a;
}

const methods: Record<string, (p: Record<string, unknown>) => unknown> = {
  factorize: (p) => factorize(Number((p as { number?: number }).number ?? 0)),
  fibonacci: (p) => fibonacci(Number((p as { n?: number }).n ?? 0)),
  greet: (p) => `你好，${(p as { name?: string }).name ?? '世界'}！`,
};

const rl = createInterface({ input: process.stdin, terminal: false });
rl.on('line', (line) => {
  let req: Record<string, unknown>;
  try {
    req = JSON.parse(line) as Record<string, unknown>;
  } catch {
    return;
  }
  const method = req.method as string | undefined;
  const id = req.id;
  const handler = method ? methods[method] : undefined;
  if (!handler) {
    process.stdout.write(
      JSON.stringify({ jsonrpc: '2.0', id, error: { code: -32601, message: `unknown method ${method}` } }) + '\n',
    );
    return;
  }
  try {
    const result = handler((req.params ?? {}) as Record<string, unknown>);
    process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, result }) + '\n');
  } catch (e) {
    process.stdout.write(
      JSON.stringify({ jsonrpc: '2.0', id, error: { code: -32603, message: String(e) } }) + '\n',
    );
  }
});
