/**
 * 构建控制台：bun 打包 TS，静态文件拷进 Python 侧的托管目录。
 *
 * 产物入库（butler/core/system/schedule_ui），所以不装 Node 也能访问 /ui/schedule。
 */
import { execFileSync } from "node:child_process";
import { cp, mkdir, readFile, rm, stat } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const webRoot = resolve(here, "..");
const appDir = resolve(webRoot, "apps/dashboard");
const outDir = resolve(webRoot, "..", "butler/core/system/schedule_ui");

await rm(outDir, { recursive: true, force: true });
await mkdir(outDir, { recursive: true });

execFileSync(
  "bun",
  [
    "build",
    resolve(appDir, "src/main.ts"),
    "--outfile",
    resolve(outDir, "app.js"),
    "--target",
    "browser",
    "--format",
    "esm",
    "--minify",
  ],
  { stdio: "inherit" },
);

await cp(resolve(appDir, "index.html"), resolve(outDir, "index.html"));
await cp(resolve(appDir, "src/styles.css"), resolve(outDir, "styles.css"));

const files = ["index.html", "styles.css", "app.js"];
for (const name of files) {
  const info = await stat(resolve(outDir, name));
  console.log(`  ${name.padEnd(12)} ${(info.size / 1024).toFixed(1)} KB`);
}
const html = await readFile(resolve(outDir, "index.html"), "utf8");
if (html.includes("<script>") || html.includes(" style=")) {
  throw new Error("index.html 里有内联脚本或内联样式，会被 CSP(default-src 'self') 拦掉");
}
console.log(`built -> ${outDir}`);
