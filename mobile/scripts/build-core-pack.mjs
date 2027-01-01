#!/usr/bin/env node
/**
 * 把整个 Butler 仓库打包成手机端 core.zip。
 *
 *   node scripts/build-core-pack.mjs
 *   MOCK_PACK_DIR=/tmp/butler-mock-packs node scripts/build-core-pack.mjs
 *
 * 产物结构（整体搬迁，不是子集）：
 *   core.zip
 *     butler/…  package/…  programs/…  skills/…
 *     config/…  bin/…  capabilities/…  scripts/…  assets/…
 *     butler.py  butler_cli.py  butler_launcher.py
 *     pyproject.toml  requirements.txt  VERSION
 *     mobile-core.json   ← 覆盖范围与依赖分级
 */
import { createRequire } from 'node:module';
import { mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { zipSync } from 'fflate';

const require = createRequire(import.meta.url);
const {
  INCLUDE_ROOTS,
  INCLUDE_FILES,
  SKIP_DIRS,
  SKIP_EXT,
  isNativeBinary,
  resolveDependencies,
} = require('./runtime-layout.cjs');

const repoRoot = resolve(process.cwd(), '..');
const outputDir = process.env.MOCK_PACK_DIR || '/tmp/butler-mock-packs';
const output = join(outputDir, 'core.zip');

const entries = {};
const skipped = { dirs: new Set(), binaries: [], missing: [] };
const perRoot = {};

function walk(root, absolute) {
  for (const name of readdirSync(absolute)) {
    if (SKIP_DIRS.has(name)) {
      skipped.dirs.add(name);
      continue;
    }
    const full = join(absolute, name);
    const info = statSync(full);
    if (info.isDirectory()) {
      walk(root, full);
      continue;
    }
    const ext = name.includes('.') ? name.slice(name.lastIndexOf('.')).toLowerCase() : '';
    if (SKIP_EXT.has(ext)) continue;

    const buffer = readFileSync(full);
    if (!ext && isNativeBinary(buffer)) {
      skipped.binaries.push(relative(repoRoot, full).replace(/\\/g, '/'));
      continue;
    }

    const rel = relative(repoRoot, full).replace(/\\/g, '/');
    entries[rel] = new Uint8Array(buffer);
  }
}

let totalBytes = 0;
for (const folder of INCLUDE_ROOTS) {
  const absolute = join(repoRoot, folder);
  try {
    if (!statSync(absolute).isDirectory()) continue;
  } catch {
    skipped.missing.push(folder);
    continue;
  }
  const before = Object.keys(entries).length;
  walk(repoRoot, absolute);
  perRoot[folder] = Object.keys(entries).length - before;
}

for (const file of INCLUDE_FILES) {
  const absolute = join(repoRoot, file);
  try {
    entries[file] = new Uint8Array(readFileSync(absolute));
  } catch {
    skipped.missing.push(file);
  }
}

for (const [name, bytes] of Object.entries(entries)) {
  totalBytes += bytes.byteLength;
  if (name === 'mobile-core.json') delete entries[name];
}

const version = readFileSync(join(repoRoot, 'VERSION'), 'utf8').trim();
const dependencies = resolveDependencies(repoRoot);

const manifest = {
  version,
  builtAt: new Date().toISOString(),
  source: repoRoot,
  layout: {
    roots: INCLUDE_ROOTS,
    files: INCLUDE_FILES,
    perRoot,
  },
  stats: {
    files: Object.keys(entries).length,
    bytes: totalBytes,
  },
  dependencies,
  skipped: {
    dirs: [...skipped.dirs].sort(),
    nativeBinaries: skipped.binaries.sort(),
    missing: skipped.missing,
  },
};

entries.VERSION = new TextEncoder().encode(`${version}\n`);
entries['mobile-core.json'] = new TextEncoder().encode(JSON.stringify(manifest, null, 2));

const zipped = zipSync(entries, { level: 6 });
mkdirSync(outputDir, { recursive: true });
writeFileSync(output, Buffer.from(zipped));

console.log(`[core-pack] ${manifest.stats.files} files, 源文件 ${(totalBytes / 1024 / 1024).toFixed(2)} MB`);
console.log(`[core-pack] 压缩后 ${(zipped.byteLength / 1024 / 1024).toFixed(2)} MB -> ${output}`);
console.log('[core-pack] 目录覆盖：');
for (const [folder, count] of Object.entries(perRoot)) {
  console.log(`  ${folder.padEnd(14)} ${count} 个文件`);
}
if (skipped.missing.length) {
  console.log(`[core-pack] 仓库中不存在：${skipped.missing.join(', ')}`);
}
if (skipped.binaries.length) {
  console.log(`[core-pack] 跳过 ${skipped.binaries.length} 个跨平台不可用的原生二进制：`);
  for (const item of skipped.binaries.slice(0, 8)) console.log(`  - ${item}`);
}
console.log(
  `[core-pack] 依赖：随包安装 ${dependencies.install.length}，` +
    `待真机验证 ${dependencies.pending.length}，桌面专属 ${dependencies.excluded.length}`,
);
for (const item of dependencies.excluded) {
  console.log(`  × ${item.name}：${item.reason}`);
}
