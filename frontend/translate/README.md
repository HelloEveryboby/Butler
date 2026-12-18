# Butler Translate · 浏览器双语对照扩展

把本机 Butler 的翻译后端接到浏览器上：**段落级双语对照、滚动到哪翻到哪、原文不丢、排版不变**。
翻译能力（缓存、术语表、翻译记忆、文档上下文、可信度门禁）全在后端，扩展只负责“在页面上摆好”。

## 和沉浸式翻译的差距

| 能力 | 本扩展 | 说明 |
| --- | --- | --- |
| 段落级双语对照、就地插入 | ✅ | 原文包进 `.butler-tr-original`，译文 `.butler-tr` 紧随其后 |
| 保留段内链接 / 行内代码 / 图片 | ✅ | `⟦n⟧` 占位还原；占位被模型吃掉则退化为纯文本，不破坏 DOM |
| 滚动懒翻、SPA 增量 | ✅ | `IntersectionObserver` + `MutationObserver`（400ms 防抖） |
| 三态切换（双语 / 仅译文 / 关闭） | ✅ | `html` 上两个 class 驱动，切换不重翻 |
| 悬停看原文 | ✅ | 仅译文模式下悬停译文，原文以删除线形式露出来 |
| 悬停显示当前段译文 | ✅ | 「悬停」显示方式：只有鼠标所在段落露译文，`Alt+S` 快切 |
| 译文样式可自定义 | ✅ | 简洁 / 左侧细线 / 虚线下划线 / 浅底色块，字号可调（`--butler-tr-scale`） |
| 智能正文识别 | ✅ | 优先 `article/main`，跳过 `nav/aside/footer/form`；可切「整页」 |
| 划词翻译 + 发音 | ✅ | 小气泡展示译文，🔊 用浏览器 TTS 读原文 |
| 输入框翻译 | ✅ | 输入框里连按 3 次空格，整段替换成译文（走原生 setter，框架也认） |
| 全文译名一致 | ✅ | 翻译前 `translate.begin` 抽一次术语写进术语表，后面所有批次共享 |
| PDF 页内双语 | ❌ | 后端能做 `export.pdf` 双语导出，页内叠加要 pdf.js 覆盖层，未实现 |
| 字幕 / 图片翻译 | ❌ | 后端有 OCR 与字幕骨架，扩展侧未接 |
| 站内 iframe、Shadow DOM、虚拟滚动列表 | ❌ | 目前只处理主文档的常规块级节点与 `div` 布局站点 |

## 技术栈与源码结构

源码是 **TypeScript**（`strict` 打开），用 `tsc` 直接编成 Chrome 能跑的 classic script，
**不引入打包器**——扩展本来就不大，少一层工具链少一类问题：

```
src/
  shared.ts        # 设置默认值 + 协议/消息类型（全局命名空间 ButlerShared）
  content.ts       # 注入主逻辑：扫描、批次、渲染、样式、悬停、输入框、划词
  background.ts    # service worker：WebSocket、RPC 配对、快捷键、右键菜单、角标
  popup.ts         # 弹窗
  options.ts       # 设置页
  globals.d.ts     # service worker 的 importScripts 声明
dist/              # tsc 产物，随仓库提交（克隆后可直接「加载已解压」）
```

四个入口都是普通脚本：`shared.js` 由 `manifest.content_scripts` 先加载、
`importScripts("shared.js")` 在 worker 里引入、两个页面用两个 `<script>` 依次引入，
所以不需要 ESM 也不需要 bundle，类型仍然是共享的一份。

```bash
cd frontend/translate
npm install          # 只装 typescript + @types/chrome
npm run build        # 或 npm run watch
npm run typecheck    # 不产物，只查类型
```

## 安装

1. 启动后端（必须，否则扩展只会提示连不上）：

   ```bash
   python -m package.document.translate_system.cli serve --port 8765
   # 或者
   frontend/translate/scripts/start-server.sh 8765
   ```

2. Chrome / Edge 打开 `chrome://extensions` → 打开「开发者模式」→「加载已解压的扩展程序」→ 选本目录
   `frontend/translate`（`dist/` 已随仓库提交；改了 `src/*.ts` 记得 `npm run build`）。

3. 打开任意英文网页，`Alt+T` 或点扩展图标 → 「双语」。

## 使用

- **Alt+T**：在本页开关（关闭 ↔ 双语）。
- **Alt+W**：双语 ↔ 仅译文。
- **Alt+S**：常显 ↔ 悬停显示当前段译文。
- **弹窗**：三态切换、目标语言、本页进度、后端连接状态（红绿点）。
- **划词**：选中文本 → 右键「用 Butler 翻译选中文本」，气泡里点 🔊 朗读原文。
- **输入框**：在任意输入框里连按 3 次空格，整段译成目标语言。
- **进度**：扩展图标上的百分比角标 = 已译段落 / 已发现段落。

## 设置（弹窗 → 连接与高级设置）

| 项 | 默认 | 作用 |
| --- | --- | --- |
| WebSocket 地址 | `ws://127.0.0.1:8765` | 指向本机后端 |
| 目标语言 | `zh-CN` | 跟随后端；换语言会重新建缓存键 |
| 最少字符数 | 8 | 太短的块（按钮、标签）不翻，避免翻烂界面 |
| 每批最大字符数 | 1200 | 越大越快，过大容易撞模型输出上限 |
| 打开网页时自动翻译 | 关 | 目标语言与页面语言相同时自动跳过 |
| 先抽文档术语 | 开 | 多一次模型调用，换全文译名一致 |
| 译文样式 | 简洁 | 简洁 / 细线 / 下划线 / 色块 |
| 译文字号 | 1.0 | 相对原文的倍数，0.8–1.2 |
| 显示方式 | 常显 | 常显 / 悬停显示当前段 |
| 翻译范围 | 智能正文 | 智能正文 / 整页 |

## 拿真实文章量一遍

```bash
# 默认用不花钱的占位 provider，量的是「翻全没、翻坏没」
xvfb-run -a python3 frontend/translate/scripts/check_article.py --url https://paulgraham.com/greatwork.html --out /tmp/art

# 配好真实模型后（config 里填 key）量真译文
xvfb-run -a python3 frontend/translate/scripts/check_article.py --url <url> --engine config

# 想细看漏在哪：给页面挂 dataset.butlerDebug=1，控制台会打印切段统计
```

2026-12 实测（占位 provider，只反映版面/覆盖，不代表译文质量）：

| 页面 | 类型 | 长段落 | 覆盖率 | 调用 | 字符 | 耗时 |
| --- | --- | --- | --- | --- | --- | --- |
| paulgraham.com/greatwork | 纯文本 + `<br>` | 232 | 99.1% | 72 | 66.5k | 26s |
| simonwillison.net | 博客列表 | 205 | 100% | 30 | 18.9k | 21s |
| developer.mozilla.org · Fetch API | 文档（代码多） | 33 | 100% | 7 | 2.0k | 14s |

三篇都是 `<pre>/<code>` 未被动、占位符零泄漏、段内链接全保留。告一段落前
`greatwork` 那篇的覆盖率是 **0%**——整篇文章塞在一个 `<td>` 里、靠 `<br>` 分段，
一个块级元素都没有；`synthesizeRuns()` 就是为这类页面补的按 `<br>` 切段兜底。

## 自检

```bash
# 真后端 + 真 Chromium（Linux 无显示器时用 xvfb）
xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py
```

脚本会先检查并自动编译 `src → dist`（`dist` 比源码旧就重编），再验证 17 项：批量协议顺序与空串直通、译文注入位置、`<pre>` 与 `translate=no` 不被碰、
段内链接保留、`li` 内联注入、三态切换的 computed style、关闭后 DOM 不丢、同屏批次合并、
智能模式跳过导航与页脚、默认样式无边框、样式切换生效、悬停模式的显隐、输入框三击空格翻译。

截图（可选）：`SHOT_DIR=/tmp/shots xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py`
