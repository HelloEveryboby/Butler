#!/usr/bin/env node
/**
 * 把当前仓库的真实 Python 内核打包成 android 资源包里的 core.zip。
 * 输出默认写到 /tmp/butler-mock-packs/core.zip，供 mock-pack-server 使用。
 *
 *   node scripts/build-core-pack.mjs
 *   MOCK_PACK_DIR=/tmp/butler-mock-packs node scripts/build-core-pack.mjs
 *
 * 产物结构：
 *   core.zip
 *     butler/core/api.py
 *     package/core_utils/...
 *     config/config.yaml
 *     skills/...
 */
import { readdirSync, readFileSync, statSync, writeFileSync, mkdirSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { zipSync } from 'fflate';

const repoRoot = resolve(process.cwd(), '..');
const outputDir = process.env.MOCK_PACK_DIR || '/tmp/butler-mock-packs';
const output = join(outputDir, 'core.zip');
const include = ['butler', 'package', 'config', 'skills'];
const skipDir = new Set([
  '__pycache__',
  'node_modules',
  '.git',
  'tests',
  'data',
  'logs',
  '.pytest_cache',
]);
const skipExt = new Set(['.pyc', '.pyo', '.zip', '.log']);

const entries = {};

function walk(root, absolute) {
  for (const name of readdirSync(absolute)) {
    if (skipDir.has(name)) continue;
    const full = join(absolute, name);
    const info = statSync(full);
    if (info.isDirectory()) {
      walk(root, full);
      continue;
    }
    const ext = name.includes('.') ? name.slice(name.lastIndexOf('.')) : '';
    if (skipExt.has(ext)) continue;
    const rel = relative(root, full).replace(/\\/g, '/');
    entries[rel] = new Uint8Array(readFileSync(full));
  }
}

for (const folder of include) {
  const absolute = join(repoRoot, folder);
  try {
    if (statSync(absolute).isDirectory()) walk(repoRoot, absolute);
  } catch {
    console.warn(`[core-pack] skip missing folder: ${folder}`);
  }
}

const version = readFileSync(join(repoRoot, 'VERSION'), 'utf8').trim();
entries['VERSION'] = new TextEncoder().encode(`${version}\n`);
entries['mobile-core.json'] = new TextEncoder().encode(
  JSON.stringify({ version, builtAt: new Date().toISOString(), source: repoRoot }, null, 2),
);

const zipped = zipSync(entries, { level: 6 });
mkdirSync(outputDir, { recursive: true });
writeFileSync(output, Buffer.from(zipped));
console.log(`[core-pack] ${Object.keys(entries).length} files -> ${output}`);
console.log(`[core-pack] size: ${(zipped.byteLength / 1024 / 1024).toFixed(2)} MB`);
