# Butler Translate · 沉浸式双语扩展（v0.4）

把本机 Butler 的翻译后端接到浏览器上：**网页段落双语、划词即译、输入框翻译与实时浮窗、Alt 悬停即时译、
PDF 页内双语（含扫描件 OCR）、视频字幕双语、漫画气泡原位重绘、会议实时字幕同传、文档双语导出**——翻译能力（缓存、术语表、翻译记忆、
文档上下文、可信度门禁）全在后端，扩展只负责「在页面上摆好」，全程不连云端。

对照基准是 Immersive Translate 1.36.8（真实扩展包经 REA 分析 + 配置核对），完整对照矩阵与逆向证据见
[`docs/TRANSLATE_PARITY.md`](../../docs/TRANSLATE_PARITY.md) 与
[`docs/translate-parity/immersive-v1.36.8-groundtruth.json`](../../docs/translate-parity/immersive-v1.36.8-groundtruth.json)。

## 功能一览

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 段落级双语对照、就地插入 | ✅ | 原文包进 `.butler-tr-original`，译文 `.butler-tr` 紧随其后或置上 |
| 保留段内链接 / 行内代码 / 图片 | ✅ | `⟦n⟧` 占位还原；占位被模型吃掉则退化为纯文本，不破坏 DOM |
| 双语 / 仅译文 / 关闭 / 悬停段 | ✅ | `html` 上 class 驱动，切换不重翻；`Alt+T` / `Alt+W` / `Alt+S` |
| 译文位置 | ✅ | 原文下方（默认）/ 原文上方 |
| 译文样式（27 种） | ✅ | 覆盖沉浸式 24 种语义：简洁、无样式、不透明度、虚线边框、细虚线、波浪线、原生下划线/虚线/点线、高亮、马克笔 2、模糊学习、边框、底色、引用、加粗、斜体、分割线、弱化、白纸阴影等；字号 0.8–1.5 可调 |
| 自定义 CSS / 不翻译选择器 | ✅ | 设置页填写，所有网页生效 |
| 智能正文识别 | ✅ | 优先 `article/main`，跳过 `nav/aside/footer/form`；可切「整页」 |
| 已是目标语言的段落 | ✅ | 按字符构成判断，不送翻（中文页不重复翻） |
| 滚动懒翻、SPA 增量 | ✅ | `IntersectionObserver` + `MutationObserver`（400ms 防抖） |
| iframe / 开放 Shadow DOM | ✅ | 所有 frame 注入；递归 ShadowRoot 扫描并挂观察器 |
| 网站规则 | ✅ | URL 通配（`*`）→ 总是自动翻译 / 从不翻译 / 进入即双语 / 进入即仅译文；首条命中生效；弹窗一键加 |
| 划词即译 | ✅ | 选中文本自动弹气泡（可关），或右键菜单；气泡含原文、译文、🔊 朗读、复制、15s 自动收起、Esc 关闭 |
| 输入框翻译 | ✅ | 连按 3 次空格或 `Alt+I`；替换原文 / 保留原文追加译文 |
| 输入框实时译文浮窗 | ✅ | 输入停顿 650ms 自动出浮窗：替换原文 / 保留双语 / 复制 / 关闭，不打断输入 |
| 按住 Alt 悬停即时译 | ✅ | 不开启整页翻译也能看当前段译文，松开即收 |
| 仅译文下悬停看原文 | ✅ | 悬停译文时原文以删除线露出来，1.5s 自动收回 |
| 页面浮球 | ✅ | 右下角「译」一键开关本页翻译 |
| 全文译名一致 | ✅ | 翻译前 `translate.begin` 抽术语写进术语表，所有批次共享 |
| 术语库管理 | ✅ | 设置页增删术语（`glossary.list/add/remove`） |
| 翻译源 / AI 专家预设切换 | ✅ | 设置页列出并切换主翻译源（`providers.*`）与预设（`preset.*`） |
| PDF 页内双语 | ✅ | 内置 pdf.js 阅读页：逐页懒渲染、段落聚块、原位同色覆盖；双语/仅译文、缩放、翻页、本地文件/拖拽/URL |
| 扫描件 PDF OCR | ✅ | 纯图片页无文字层时自动逐页 OCR（canvas → `translate.image` → 按 bbox 回填译文），工具栏可关 |
| 视频字幕双语 | ✅（17 站适配） | YouTube / Bilibili DOM 字幕 + 内置视频站适配表 + 原生 `<video><track>`；顺序、仅译文、学习模式（译文模糊，悬停看清） |
| 图片 / 漫画翻译 | ✅ | 悬停「译图」/右键 → 本地 OCR + 气泡级原位重绘（按 OCR bbox 采样底色/字色、圆角覆盖、自动字号换行居中），工具栏切换原文/译文；15 个漫画站自动出「译本页漫画」并支持自动译 |
| 会议实时字幕同传 | ✅（6 站适配） | Google Meet / Zoom Web / Teams / 腾讯会议 / 飞书会议 / Webex：轮询会议自带字幕，底部浮层显示原文+译文，可收起，设置页可调字号 |
| 内置站点适配表 | ✅ | 38 个站点：视频字幕 17、漫画 15、会议同传 6；弹窗显示当前站适配类型，设置页列出清单 |
| 多浏览器打包 | ✅ | `scripts/package_browsers.py` 一键产出 Chrome / Firefox / Safari 三个 zip（Firefox 用 `background.scripts` 双脚本） |
| 文档双语导出 | ✅ | 设置页上传 PDF/EPUB/TXT/MD/HTML/SRT/VTT → 后端 `export.document` → 下载双语文件 |

## 技术栈与源码结构

源码是 **TypeScript**（`strict` 打开），用 `tsc` 直接编成 Chrome 能跑的 classic script，
**不引入打包器**（唯一 vendored 运行时是 PDF 阅读页用的 pdf.js）：

```
src/
  shared.ts        # 设置默认值、27 种样式/规则、协议与消息类型（全局命名空间 ButlerShared）
  adapters.ts      # 内置站点适配表：视频字幕 17 / 漫画 15 / 会议同传 6
  content.ts       # 注入主逻辑：扫描、批次、渲染、样式、位置、悬停、划词、输入框与实时浮窗、浮球、Shadow DOM
  subtitle.ts      # 视频字幕双语覆盖层（YouTube / Bilibili / 站点适配器 / 原生 textTracks）
  image.ts         # 图片翻译：悬停按钮 / 右键 / 文本浮层 / 漫画气泡级 canvas 原位重绘
  meeting.ts       # 会议实时字幕同传浮层（会议站适配器）
  background.ts    # service worker：WebSocket、RPC 配对、快捷键、右键菜单、图片抓取、角标
  popup.ts         # 弹窗
  options.ts       # 设置页（连接/翻译源/术语库/规则/样式/文档导出）
dist/              # tsc 产物，随仓库提交（克隆后可直接「加载已解压」）
pdf.html           # PDF 双语阅读页
pdf-viewer.js      # PDF 渲染 + 文本聚块 + 译文覆盖层（ES module，引用 vendor/pdfjs）
vendor/pdfjs/      # pdfjs-dist 4.10.38（pdf.min.mjs / worker / standard_fonts / cmaps / LICENSE）
content.css        # 27 种译文样式 + 气泡 + 浮球 + 字幕 + 图片/漫画覆盖层 + 输入框浮窗 + 会议面板
```

`shared.js` 由 `manifest.content_scripts` 先加载、`importScripts("shared.js")` 在 worker 里引入、
各页面用 `<script>` 依次引入，类型仍是共享的一份。

```bash
cd frontend/translate
npm install          # 只装 typescript + @types/chrome
npm run build        # 或 npm run watch
npm run typecheck    # 不出产物，只查类型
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
   需要其他浏览器包时运行 `python3 frontend/translate/scripts/package_browsers.py --out build/translate`，
   会生成 `butler-translate-0.4.0-chrome.zip` / `-firefox.zip` / `-safari.zip`；Safari 包需在 macOS 上用
   `xcrun safari-web-extension-converter` 转换签名，Firefox 包用 `about:debugging` 加载临时扩展。

3. 打开任意英文网页，`Alt+T` 或点扩展图标 → 「双语」。

## 使用

- **Alt+T**：在本页开关（关闭 ↔ 双语）。
- **Alt+W**：双语 ↔ 仅译文。
- **Alt+S**：常显 ↔ 悬停显示当前段译文。
- **Alt+I**：翻译当前聚焦的输入框（也可在输入框连按 3 次空格；停顿 650ms 还会弹出实时译文浮窗）。
- **会议同传**：进入支持的会议站后自动显示底部同传浮层，可在弹窗或设置页开关/收起。
- **按住 Alt 悬停段落**：「偷看」这一段译文（无需整页开启）。
- **划词**：选中即弹气泡；或右键「用 Butler 翻译选中文本」。
- **图片**：鼠标悬停大图 → 右上角「译图」；或右键「用 Butler 翻译图片（本地 OCR）」。漫画站会直接出现「译本页漫画」工具条，译文原位重绘在气泡上，可一键切回原文。
- **PDF**：弹窗点「📄 PDF 双语阅读」（带当前标签页 URL 打开）；在阅读页里可选本地文件、拖拽，或从设置页进；纯图片扫描页自动 OCR。
- **字幕**：YouTube / B 站有字幕时自动显示双语覆盖层（可在设置页/弹窗关掉）。
- **文档**：设置页 →「文档双语导出」→ 选文件 → 生成并下载。
- **弹窗**：三态、目标语言、27 种样式、位置、显示方式、范围、输入框方式、11 个开关、站点适配提示、
  本站规则（总是 / 永不 / 清除）、后端红绿点与翻译源。
- **进度**：扩展图标上的百分比角标 = 已译段落 / 已发现段落。

## 设置项（弹窗 / 设置页）

| 项 | 默认 | 作用 |
| --- | --- | --- |
| WebSocket 地址 | `ws://127.0.0.1:8765` | 指向本机后端 |
| 目标语言 | `zh-CN` | 换语言会重新建缓存键 |
| 最少字符数 | 8 | 太短的块（按钮、标签）不翻 |
| 每批最大字符数 | 1200 | 越大越快，过大容易撞模型输出上限 |
| 打开网页时自动翻译 | 关 | 目标语言与页面语言相同时自动跳过 |
| 先抽文档术语 | 开 | 多一次模型调用，换全文译名一致 |
| 译文样式 / 字号 | 简洁 / 1.0 | 27 种样式，字号 0.8–1.5 |
| 译文位置 | 原文下方 | 下方 / 上方 |
| 显示方式 | 常显 | 常显 / 悬停当前段 |
| 翻译范围 | 智能正文 | 智能正文 / 整页 |
| 划词即译 | 开 | 选中即弹气泡；关掉后仅右键菜单 |
| 按住 Alt 悬停译 | 开 | Alt + 悬停即时译文 |
| 页面浮球 | 开 | 右下角「译」开关 |
| 输入框译文 | 替换原文 | 替换 / 保留原文追加译文 |
| 输入框实时浮窗 | 开 | 停顿 650ms 弹浮窗，可替换原文 / 保留双语 |
| 图片气泡重绘 | 开 | OCR 有分块坐标时原位重绘图片/漫画气泡 |
| 漫画自动译 | 关 | 进入漫画站自动出「译本页漫画」 |
| 扫描件 PDF OCR | 开 | PDF 无文字层时逐页 OCR 回填 |
| 会议同传 | 开（自动） | 会议站自动同传、显示原文、字号 20 |
| 视频字幕双语 | 开（自动） | 字幕开关、自动开始、显示方式、顺序、字号、学习模式 |
| 图片翻译入口 | 开 | 图片总开关与悬停按钮 |
| 自定义 CSS / 不翻译选择器 | 空 | 追加到所有网页 / CSS 选择器排除区域 |
| 网站规则 | 空 | `[{pattern, action}]`，首条命中的生效 |

## 拿真实文章量一遍

```bash
# 默认用不花钱的占位 provider，量的是「翻全没、翻坏没」
xvfb-run -a python3 frontend/translate/scripts/check_article.py --url https://paulgraham.com/greatwork.html --out /tmp/art

# 配好真实模型后（config 里填 key）量真译文
xvfb-run -a python3 frontend/translate/scripts/check_article.py --url <url> --engine config

# 想细看漏在哪：打开控制台调试开关（或 dataset.butlerDebug = "1"），会打印切段统计
```

2026-12 实测（占位 provider，只反映版面/覆盖，不代表译文质量）：

| 页面 | 类型 | 长段落 | 覆盖率 | 调用 | 字符 | 耗时 |
| --- | --- | --- | --- | --- | --- | --- |
| paulgraham.com/greatwork | 纯文本 + `<br>` | 232 | 99.1% | 72 | 66.5k | 26s |
| simonwillison.net | 博客列表 | 205 | 100% | 30 | 18.9k | 21s |
| developer.mozilla.org · Fetch API | 文档（代码多） | 33 | 100% | 7 | 2.0k | 14s |

## 自检

```bash
# 真后端 + 真 Chromium（Linux 无显示器时用 xvfb）
xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py
```

脚本会先检查并自动编译 `src → dist`（`dist` 比源码旧就重编），**41 项断言**全过才算绿：

- 原有 17 项：批量协议顺序与空串直通、译文注入位置、`<pre>` 与 `translate=no` 不被碰、段内链接保留、
  `li` 内联注入、三态切换 computed style、关闭后 DOM 不丢、同屏批次合并、智能模式跳过导航/页脚、
  默认样式无边框、样式切换生效、悬停模式显隐、输入框三击空格；
- 新增 17 项：页面浮球、高亮/模糊样式、译文置上、划词即译气泡（工具条 + Esc 关闭）、输入框双语、
  Shadow DOM 翻译、iframe 翻译、永不翻译规则、总是翻译规则覆盖全局、Alt 悬停即时译（松开即收）、
  字幕双语与跟随更新（`www.youtube.com` 本地映射的假播放器）、PDF 页内译文（真实生成 PDF，双语→仅译文）、
  图片翻译浮层（OCR 服务端替身，验证扩展→后台→后端全链路）、设置页 18 样式/术语库/规则保存、
  文档双语导出下载。

截图（可选）：`SHOT_DIR=/tmp/shots xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py`

v0.4 新增 7 项断言：虚线边框、波浪线样式、输入框实时译文浮窗、漫画覆盖层 canvas 像素与切换原文、
WEBTOON 站点适配、Google Meet 同传与字幕更新、扫描件 PDF OCR 回填、设置页 24+ 样式与适配表摘要。

后端协议/导出单测：`python3 -m pytest tests/translate_system -q` → **97 passed, 3 skipped**
（新增 `test_ocr_regions.py` 覆盖 OCR 行聚合与 `translate.image` 的 `regions/width/height`，
`test_browser_packages.py` 覆盖三浏览器 zip 与 Firefox manifest 守卫）。全量：
`python3 -m pytest tests -q --ignore=tests/e2e` → **1467 passed, 6 skipped**。
