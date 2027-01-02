/**
 * 构建前端：bun 打包 TS，静态文件拷进 Python 侧的托管目录。
 *
 * 两个应用，共用一套产物规范（不装 Node 也能访问）：
 *   - apps/dashboard  → butler/core/system/schedule_ui   → /ui/schedule
 *   - apps/butler-ui  → butler/core/system/ui_app        → /ui/app
 *
 * 产物里不能有内联脚本或内联样式：网关的 CSP 是 default-src 'self'，
 * 一旦内联就会被浏览器拦掉，页面白屏比报错更难查，所以在这里直接拒绝构建。
 */
import { execFileSync } from "node:child_process";
import { cp, mkdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { expandThemeCss } from "./theme.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const webRoot = resolve(here, "..");

const targets = [
  {
    name: "schedule",
    appDir: resolve(webRoot, "apps/dashboard"),
    outDir: resolve(webRoot, "..", "butler/core/system/schedule_ui"),
  },
  {
    name: "panel",
    appDir: resolve(webRoot, "apps/butler-ui"),
    outDir: resolve(webRoot, "..", "butler/core/system/ui_app"),
  },
];

async function build({ name, appDir, outDir }) {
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
  if (name === "panel") {
    // 面板支持「跟随系统 / 浅色 / 深色」三档：把 dark 媒体查询展开成 data-theme 强制层
    const css = await readFile(resolve(appDir, "src/styles.css"), "utf8");
    await writeFile(resolve(outDir, "styles.css"), expandThemeCss(css), "utf8");
  } else {
    await cp(resolve(appDir, "src/styles.css"), resolve(outDir, "styles.css"));
  }

  for (const file of ["index.html", "styles.css", "app.js"]) {
    const info = await stat(resolve(outDir, file));
    console.log(`  ${file.padEnd(12)} ${(info.size / 1024).toFixed(1)} KB`);
  }

  const html = await readFile(resolve(outDir, "index.html"), "utf8");
  if (html.includes("<script>") || html.includes(" style=")) {
    throw new Error(`${name}: index.html 里有内联脚本或内联样式，会被 CSP(default-src 'self') 拦掉`);
  }
  if (!html.includes("./app.js")) {
    throw new Error(`${name}: index.html 没有引用 ./app.js`);
  }
  console.log(`built ${name} -> ${outDir}`);
}

for (const target of targets) {
  await build(target);
}
