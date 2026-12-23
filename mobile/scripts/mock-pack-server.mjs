#!/usr/bin/env node
/**
 * 本地资源清单服务器，用于验证下载、进度、暂停与 Range 续传。
 * 仅用于开发：生成的是缩小版占位文件，不是真实模型或内核。
 *
 *   node scripts/mock-pack-server.mjs
 *   # http://127.0.0.1:8788/manifest.json
 */
import { createServer } from 'node:http';
import {
  appendFileSync,
  createReadStream,
  existsSync,
  mkdirSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { join } from 'node:path';
import { zipSync, strToU8 } from 'fflate';

const PORT = Number(process.env.MOCK_PACK_PORT || 8788);
const DIR = process.env.MOCK_PACK_DIR || '/tmp/butler-mock-packs';
const MB = 1024 * 1024;

mkdirSync(DIR, { recursive: true });

function patternBuffer(bytes, seed) {
  const buffer = Buffer.allocUnsafe(bytes);
  for (let i = 0; i < bytes; i += 1) {
    buffer[i] = (i * 31 + seed * 17) & 0xff;
  }
  return buffer;
}

function ensureFile(name, bytes, seed) {
  const target = join(DIR, name);
  if (!existsSync(target) || statSync(target).size !== bytes) {
    console.log(`[mock-pack] generating ${name} (${(bytes / MB).toFixed(1)} MB)`);
    writeFileSync(target, patternBuffer(bytes, seed));
  }
  return target;
}

const coreZip = join(DIR, 'core.zip');
if (!existsSync(coreZip)) {
  const zipped = zipSync({
    'README.txt': strToU8(
      'Mock core archive for download verification. Replace with the real Butler core payload for a device build.\n',
    ),
    'butler/core/mock_marker.py': strToU8('# mock marker\n'),
  });
  writeFileSync(coreZip, Buffer.from(zipped));
}

const files = {
  lite: [
    { id: 'core', name: '内核运行时（占位）', file: 'core.zip', bytes: statSync(coreZip).size, path: 'core.zip', kind: 'core' },
    { id: 'model-lite', name: '轻量模型（占位）', file: ensureFile('model-lite.bin', 8 * MB, 1), bytes: 8 * MB, path: 'models/lite.bin', kind: 'model' },
    { id: 'skills-lite', name: '基础技能（占位）', file: ensureFile('skills-lite.bin', 3 * MB, 2), bytes: 3 * MB, path: 'skills/base.bin', kind: 'skill' },
  ],
  standard: [
    { id: 'core', name: '内核运行时（占位）', file: 'core.zip', bytes: statSync(coreZip).size, path: 'core.zip', kind: 'core' },
    { id: 'model-standard', name: '标准模型（占位）', file: ensureFile('model-standard.bin', 20 * MB, 3), bytes: 20 * MB, path: 'models/standard.bin', kind: 'model' },
    { id: 'skills-standard', name: '标准技能（占位）', file: ensureFile('skills-standard.bin', 5 * MB, 4), bytes: 5 * MB, path: 'skills/standard.bin', kind: 'skill' },
  ],
  full: [
    { id: 'core', name: '内核运行时（占位）', file: 'core.zip', bytes: statSync(coreZip).size, path: 'core.zip', kind: 'core' },
    { id: 'model-full', name: '完整模型（占位）', file: ensureFile('model-full.bin', 36 * MB, 5), bytes: 36 * MB, path: 'models/full.bin', kind: 'model' },
    { id: 'skills-full', name: '完整技能（占位）', file: ensureFile('skills-full.bin', 8 * MB, 6), bytes: 8 * MB, path: 'skills/full.bin', kind: 'skill' },
  ],
};

const manifest = {
  version: `mock-${new Date().toISOString().slice(0, 19)}`,
  generatedAt: new Date().toISOString(),
  packs: Object.fromEntries(
    Object.entries(files).map(([packId, entries]) => [
      packId,
      {
        files: entries.map((entry) => ({
          id: entry.id,
          name: entry.name,
          url: `/files/${entry.file.split('/').pop()}`,
          bytes: entry.bytes,
          path: entry.path,
          kind: entry.kind,
        })),
      },
    ]),
  ),
};

const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET,OPTIONS',
  'Access-Control-Allow-Headers': 'Range,Content-Type',
  'Access-Control-Expose-Headers': 'Content-Length,Content-Range,Accept-Ranges',
};

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

const server = createServer(async (req, res) => {
  if (req.method === 'OPTIONS') {
    res.writeHead(204, CORS);
    res.end();
    return;
  }
  const url = new URL(req.url || '/', `http://127.0.0.1:${PORT}`);
  if (url.pathname === '/manifest.json') {
    const body = JSON.stringify(manifest, null, 2);
    res.writeHead(200, { ...CORS, 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
    res.end(body);
    return;
  }
  if (url.pathname.startsWith('/files/')) {
    const name = decodeURIComponent(url.pathname.slice('/files/'.length));
    const target = join(DIR, name);
    if (!target.startsWith(DIR) || !existsSync(target)) {
      res.writeHead(404, CORS);
      res.end('not found');
      return;
    }
    const size = statSync(target).size;
    const range = req.headers.range;
    let start = 0;
    let end = size - 1;
    let status = 200;
    if (range) {
      const match = /bytes=(\d+)-(\d*)/.exec(range);
      if (match) {
        start = Number(match[1]);
        if (match[2]) end = Math.min(Number(match[2]), size - 1);
        if (start >= size || start > end) {
          res.writeHead(416, { ...CORS, 'Content-Range': `bytes */${size}` });
          res.end();
          return;
        }
        status = 206;
      }
    }
    const headers = {
      ...CORS,
      'Content-Type': 'application/octet-stream',
      'Accept-Ranges': 'bytes',
      'Content-Length': String(end - start + 1),
      'Cache-Control': 'no-store',
    };
    if (status === 206) {
      headers['Content-Range'] = `bytes ${start}-${end}/${size}`;
    }
    console.log(`[mock-pack] ${status} ${name} ${start}-${end}/${size}`);
    appendFileSync(
      '/tmp/butler-mock-requests.log',
      `${new Date().toISOString()} ${status} ${name} ${start}-${end}/${size} range=${range || '-'}\n`,
    );
    res.writeHead(status, headers);

    const stream = createReadStream(target, { start, end, highWaterMark: 64 * 1024 });
    for await (const chunk of stream) {
      if (res.destroyed) break;
      if (!res.write(chunk)) {
        await new Promise((resolve) => res.once('drain', resolve));
      }
      await sleep(40);
    }
    res.end();
    return;
  }
  res.writeHead(404, CORS);
  res.end('not found');
});

server.listen(PORT, '0.0.0.0', () => {
  console.log(`[mock-pack] listening on http://0.0.0.0:${PORT}`);
  console.log(`[mock-pack] manifest: http://127.0.0.1:${PORT}/manifest.json`);
  console.log(`[mock-pack] files dir: ${DIR}`);
});
