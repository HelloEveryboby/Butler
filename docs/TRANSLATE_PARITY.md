# 翻译能力对照：对齐沉浸式翻译（Immersive Translate）

> 目标：把 Butler 的网页翻译从「能看双语」升级到「用起来像沉浸式翻译」——网页 / 划词 / 输入框 / 悬停 /
> PDF / 视频字幕 / 图片 OCR / 文档导出全场景，且翻译能力仍然全部跑在本机 Butler 后端上。
>
> 对照基准：Immersive Translate Chrome 扩展 **1.36.8**（`manifest_version: 3`，官方分发 zip）。

## 1. 逆向证据是怎么来的（REA + 静态核对）

先下载线上真实扩展包，再用 [REA](https://www.npmjs.com/package/rea-agents) 对主脚本做完整语义分析：

```bash
curl -L -o chrome-immersive-translate.zip \
  https://download.immersivetranslate.cn/latest/chrome-immersive-translate.zip
unzip -q chrome-immersive-translate.zip -d ext

npx -y rea-agents@7.2.0 analyze-javascript-application ./ext \
  --source-path manifest.json --source-path content_main.js --source-path background.js \
  --semantic-analysis complete --analysis-timeout-ms 800000 --max-heap-mb 2048 \
  --detail complete --json > rea-evidence-main.json
```

本次 REA 证据（完整 JSON 49 MB，未入库，可按上面命令复现）：

| 指标 | 值 |
| --- | --- |
| 读取的扩展文件 | 80 个（`text_bytes_read` = 6.58 MB） |
| 解析的 JS 主脚本 | 2 个（`content_main.js` 4.6 MB、`background.js` 2.4 MB） |
| 访问 AST 节点 | 324,088 |
| 语义图节点 / 证据上下文 | 20,023 / 748 |
| 路由/能力盘点来源 | 24（`coverage.application_routes = unknown`，打包脚本不暴露路由） |
| 统计发现（findings） | 134 |

同时从扩展随包配置与中文本地化文案里核对了可执行的功能事实（机器可读快照见
[`docs/translate-parity/immersive-v1.36.8-groundtruth.json`](translate-parity/immersive-v1.36.8-groundtruth.json)，
内含 `manifest.json` / `default_config.json` / `content_main.js` / `background.js` 的 SHA-256）：

- **译文样式主题共 24 种**（`translationTheme.*`）：`none / grey / dashed / dotted / dashedBorder /
  solidBorder / underline / mask / opacity / paper / background / blockquote / bold / italic /
  marker / marker2 / dividingLine / highlight / weakening / thinDashed / wavy / nativeDashed /
  nativeDotted / nativeUnderline`；其中 `mask` = 「模糊效果（学习模式）」，`weakening` = 「弱化」。
- **默认快捷键**：`toggleTranslatePage = Alt+A`、`toggleTranslateTheWholePage = Alt+W`、
  `toggleSidePanel = Alt+S`、`translateInputBox = Alt+I`；另有 9 个可绑定动作（仅译文、翻译到页尾、
  翻译遮罩、视频字幕预翻译、鼠标悬停直接翻译等）。
- **输入框翻译**：`enableInputTranslation: true`、`inputTranslationMode: "translation"`（可选保留原文）、
  `enableInputTranslationWithoutTriggerKey: true`（默认三击空格触发）、带站点屏蔽名单。
- **站点规模**：`supportedMangaSites` 238 个、`supportedVideoSubtitleSites` 220 个、内置 `rules` 823 条、
  `blockUrls` 57 个、`performanceBlockUrls` 94 个——说明它的「像原生一样好用」很大程度来自站点适配表。
- **显示模式**：`translationMode: "dual"`（另有仅译文），配合主题 CSS 与规则表决定每站表现。

## 2. 对照矩阵（升级前 → 升级后）

| 能力 | 沉浸式翻译 1.36.8 | Butler 升级前（v0.2） | Butler 升级后（v0.3） |
| --- | --- | --- | --- |
| 网页段落双语、保留内联标签 | ✅ | ✅ | ✅ 保持，另加「已是目标语言段落跳过」 |
| 显示模式 | 双语 / 仅译文 / 学习模式等 | 双语 / 仅译文 / 关闭 / 悬停段 | ✅ 相同 + 模糊学习样式 |
| 译文位置 | 可调 | 仅原文下方 | ✅ 下方 / 上方（DOM 实际换位） |
| 译文样式 | 24 种主题 | 4 种 | ✅ v0.3 18 种 → v0.4 扩到 27 种（覆盖 24 种语义，含无样式/不透明度/虚线边框/细虚线/波浪线/原生下划线·虚线·点线/马克笔 2） |
| 译文样式细节 | 字号/颜色/边距/自定义 CSS | 仅字号 | ✅ 字号 + 自定义 CSS + 不翻译选择器 |
| 网站规则 | 823 条内置规则 + 用户规则（总译/不译/按站点） | ❌ | ✅ URL 通配规则（自动/从不/双语/仅译文），弹窗一键加、设置页管理 |
| 划词翻译 | 选中即弹气泡、朗读、复制、AI 解释 | 仅右键菜单 + 朗读 | ✅ 选中即译（可关）+ 右键菜单；气泡含原文/译文/朗读/复制/15s 自动收起 |
| 输入框翻译 | 三击空格、替换/保留原文、实时浮窗 | 三击空格替换 | ✅ 三击空格 + `Alt+I`；v0.4 加输入停顿 650ms 的实时浮窗（替换 / 保留双语 / 复制 / 关闭） |
| 悬停翻译 | 按住快捷键悬停段落即译 | ❌（只有悬停显示已译段） | ✅ 按住 `Alt` 悬停任意段即时译（无需整页开启） |
| 悬停看原文 | 仅译文下悬停显示原文 | ✅ | ✅ 保持（1.5s 自动收回，防布局抖动误触） |
| 页面浮球 | ✅ | ❌ | ✅ 右下角「译」浮球一键开关 |
| iframe / 开放 Shadow DOM | ✅ | ❌ | ✅ 所有 frame 注入 + 递归 ShadowRoot 扫描与 MutationObserver |
| 全文术语一致 | ✅ 术语库 / AI 术语 | ✅ 后端抽取 + 手动术语表 | ✅ 保持；设置页可增删术语（`glossary.list/add/remove`） |
| 多翻译源切换 | ✅ 10+ 引擎 | 仅 CLI 配置 | ✅ 设置页列出并切换主翻译源（`providers.list/select`）+ AI 专家预设（`preset.list/select`） |
| PDF 页内双语 | ✅ 内置 PDF 阅读器（含扫描件 OCR） | ❌（只有后端导出） | ✅ 扩展页 `pdf.html`（随包 vendored pdf.js）：逐页懒渲染、段落聚块、原位同色覆盖层、双语/仅译文、缩放/翻页；v0.4 无文字层时逐页 OCR 回填 |
| 视频字幕双语 | ✅ 220 个站点 | ❌ | ✅ YouTube / Bilibili / 原生 `<video><track>` + v0.4 内置 17 个视频站适配表：双语覆盖层、顺序、仅译文、学习模式、跟随更新 |
| 图片/漫画翻译 | ✅ OCR + 背景修复 + 叠加，238 个漫画站 | ❌ | ✅ v0.4：OCR 按行聚合返回 `regions[].bbox`，canvas 采样底色/字色后气泡级原位重绘、自动字号换行居中，工具栏切原文/译文；15 个漫画站适配表 + 「译本页漫画」批量重绘 |
| 文档双语导出 | PDF/EPUB/TXT/HTML/字幕等 | 仅 CLI / PWA | ✅ 扩展设置页上传 → 后端 `export.document` → 下载双语文件（PDF/EPUB/TXT/MD/HTML/SRT/VTT） |
| 会议同传 | ✅ Meet/Zoom/Teams 等 | ❌ | ✅ v0.4：读取会议站自带实时字幕并翻译，底部浮层显示原文+译文、可收起、字号可调；内置 6 个会议站适配 |
| 站点适配表 | 视频 220 / 漫画 238 / 规则 823 | ❌ | ◐ v0.4 内置 38 个：视频字幕 17、漫画 15、会议 6（精选常用站，非全量搬运） |
| 多浏览器打包 | Chrome/Firefox/Safari/Edge | 仅 Chromium | ✅ v0.4：`package_browsers.py` 产出 Chrome/Firefox/Safari 三个 zip；Firefox 换 `background.scripts` |
| 会议同传 / 输入框浮窗 / 移动端 | ✅ | ❌ | ❌ 不在本次范围（见 §5） |
| 隐私 | 云端可选 | 全本地 | ✅ 全本地（扩展只与本机 WebSocket 后端通信） |

## 3. 本次落地的改动

### 3.1 扩展（`frontend/translate`，v0.3.0，仍为 TypeScript + tsc 直出，无打包器）

- `src/shared.ts`：设置从 11 项扩到 20+ 项；新增 `STYLE_NAMES`（18 种）/`SITE_RULE_LABELS`、
  `globToRegExp/ruleMatches/matchSiteRule/sitePatternFor`（兼容 `host:port`）、
  `looksLikeTargetLang`（按脚本字符合量判断目标语言段）、`rpcCall`（扩展页走后台的一次性 RPC）。
- `src/content.ts`：
  - 新增译文上/下位置与切换时的 DOM 重排、16 种新样式类、自定义 CSS 注入、不翻译选择器；
  - 开放 Shadow DOM 递归扫描 + 观察器；`all_frames: true` 注入 iframe；
  - 按住 `Alt` 悬停即时翻译当前段（`.butler-tr-preview`），不依赖整页开启；
  - 划词即译气泡（自动/关闭可设、视口内自适应定位、朗读/复制/关闭）；
  - 输入框翻译支持替换 / 保留原文双语，`Alt+I` 消息触发；
  - 页面浮球；网站规则 `never` 时整页零动作，`auto/bilingual/translated` 覆盖全局；
  - 已是目标语言的段落不送翻。
- `src/subtitle.ts`（新）：220ms 轮询字幕变化（YouTube DOM / Bilibili DOM / 原生 `textTracks`），
  翻译结果做 400 条 LRU 缓存；覆盖层 `data-mode/order/learning` 控制仅译文、上下顺序、学习模式。
- `src/image.ts`（新）：大图悬停显示「译图」按钮、右键菜单入口、结果浮层；抓图与 OCR 由后台完成。
- `src/background.ts`：新增 `butler-rpc` 一次性 RPC 通道、图片抓取 + base64 + `translate.image`、
  新右键菜单（翻译选中文本 / 翻译图片 / PDF 双语阅读）、快捷键 `Alt+I` 与字幕开关命令、
  `pdf.html` 打开逻辑。
- `pdf.html` + `pdf-viewer.js`（新）+ `vendor/pdfjs/`（pdfjs-dist 4.10.38 的 `pdf.min.mjs`、
  worker、standard_fonts、cmaps、LICENSE，共 4.1 MB）：PDF 逐页 canvas 渲染 + 文本层按
  行/段落聚块 → `translate.batch` → 按块坐标铺同色译文层，支持双语/仅译文、缩放、翻页、拖拽。
- `popup.html/popup.ts`：三态、目标语言、18 种样式、位置、显示方式、范围、输入框方式，
  8 个开关、本站规则一键三键、PDF 阅读/文档导出入口、翻译源显示、后端红绿点。
- `options.html/options.ts`：后端连接（翻译源 / 预设切换）、翻译行为、字幕、样式与自定义 CSS、
  网站规则增删、术语库增删、文档双语导出（上传 → 下载）。
- `content.css`：18 种样式、上方/下方、悬停、偷看原文、浮球、气泡、字幕覆盖层、图片浮层、打印隐藏。
- `manifest.json`：版本 0.3.0；主脚本 `all_frames: true`，字幕/图片脚本仅顶层 frame。

### 3.2 后端（`package/document/translate_system/server.py`）

| 新 action | 响应 | 用途 |
| --- | --- | --- |
| `export.document` | `export.document.result` / `.error` | 通用双语导出：PDF/EPUB/HTML/TXT/MD/SRT/VTT；入参 `fileBase64|base64`、`filename`、`to`、`from`，回 `dataUrl/filename/format/size` |
| `glossary.remove` | `glossary.data`（含 `removed`） | 设置页删除术语并回传最新术语表 |
| `providers.list` / `providers.select` | `providers.data` / `providers.error` | 列出/切换主翻译源（切到降级链首位） |
| `preset.list` / `preset.select` | `preset.data` / `preset.error` | 列出/切换 AI 专家预设 |

同时修了既有 `glossary.add` / `glossary.list` / `history.list` 以及切换后的响应缺少请求 `id` 的问题
（扩展按 `id` 配对响应，缺 `id` 会让设置页 RPC 一直等）；`providers.error` / `preset.error` 也带 `id`。
`translate.image`、`export.pdf` 等既有协议保持不变。

## 4. 验证

- 后端单测：`python3 -m pytest tests/translate_system -q` → **92 passed, 3 skipped**
  （新增 `tests/translate_system/test_server_scenes.py` 覆盖上表 5 个新协议面；3 个 skip 为本机未装 pymupdf 的既有 PDF 用例）。
- 浏览器端到端：`xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py` → **34 项全部通过**
  （真 Chromium 加载已解压扩展 + 真 WS 后端 + 假 provider；新增 17 项沉浸式断言）：
  - 原有 17 项：注入位置、内联链接保留、`pre`/`translate=no` 不碰、三态 computed style、DOM 不丢、
    同屏批次合并、导航/页脚跳过、样式切换、悬停显隐、三击空格；
  - 新增 17 项：浮球、高亮/模糊样式、译文置上、划词即译气泡（含工具条与 Esc 关闭）、输入框双语、
    Shadow DOM 翻译、iframe 翻译、永不翻译规则、总是翻译覆盖全局、Alt 悬停即时译文（松开即收）、
    字幕双语与跟随更新、PDF 页内译文（双语→仅译文）、图片翻译浮层（OCR 服务端替身）、
    设置页 18 种样式/术语库增删/规则保存、文档双语导出下载。

## 5. v0.4 补全（本次）

针对 v0.3 明确列出的 6 项缺口逐项落地：

1. **漫画/图片气泡级原位重绘**
   - 后端 `ocr.py`：`OCRResult` 增加 `width/height`；pytesseract 结果按 `(block_num, par_num, line_num)`
     聚成「行」并合并 bbox（中文行内不加空格，`chi_sim+eng` 失败回退 `eng`）；PaddleOCR 记录图片尺寸。
   - 后端 `server.py::_handle_translate_image`：支持 `data:image...`；返回新增
     `regions: [{source, translated, bbox:{x0,y0,x1,y1}, confidence}]`、`width`、`height`，
     逐行走 `system.translate_batch`；无分块时保持旧整段回退。响应仍是 `translate.image.result`。
   - 前端 `image.ts`：按 `regions[].bbox` 在 canvas 上采样底色/文字色，圆角覆盖原文并按 bbox 自动
     字号换行居中重绘译文；覆盖层工具栏可切换原文/译文、关闭，滚动缩放跟随定位；保留文本浮层
     （固定在图片下方不遮挡覆盖层按钮）。15 个漫画站出现「译本页漫画」工具条，`mangaAuto` 可自动触发。
2. **扫描件 PDF OCR**：`pdf.html` 工具栏新增「扫描件 OCR」开关（`settings.pdfOcr` 默认开）；
   `pdf-viewer.js` 在文字层 `buildBlocks` 为空时把页面 canvas 缩到最长边 1600 转 JPEG →
   `translate.image` → 用返回 `width/height` 把 OCR bbox 映射为 CSS 坐标生成译文块；状态栏提示
   「第 N 页：扫描件 OCR 识别到 X 段，已完成翻译」或失败原因。
3. **会议实时字幕同传**：新增 `src/meeting.ts` + 6 个会议站适配；350ms 轮询会议自带字幕容器
   （LRU 300 缓存）→ `translate.text` → 底部浮层（原文/译文/收起/字号/显示原文开关），站点规则 `never`
   可阻断；弹窗/设置页/命令（`toggle-meeting`）可开关。
4. **输入框实时译文浮窗**：`content.ts` 输入停顿 650ms 调 `translate.text`，浮窗提供替换原文 /
   保留双语 / 复制 / 关闭；复用原生 setter 写入，Esc/外部点击/失焦清理，与三击空格/`Alt+I` 共存。
5. **内置站点适配表**：新增 `src/adapters.ts`（`ButlerShared.SITE_ADAPTERS`）38 站：视频字幕 17
   （YouTube/Bilibili/Netflix/Prime/Disney+/Vimeo/Twitch/TikTok/爱奇艺/优酷/腾讯视频/芒果/TED/Coursera/Khan/Udemy/niconico）、
   漫画 15、会议 6；字幕与会议脚本优先读取适配器的 `captionSelector/captionItemSelector`；弹窗显示当前站适配，设置页列出清单。
6. **24 种译文样式语义**：`StyleName` 扩到 27 项且兼容旧名，新增 `none/opacity/dashed-border/thin-dashed/wavy/
   native-underline/native-dashed/native-dotted/marker2`；`content.css` 补齐样式与打印隐藏。
7. **多浏览器打包**：新增 `scripts/package_browsers.py`，按运行时白名单打 Chrome/Firefox/Safari 三个 zip；
   Firefox manifest 改 `background.scripts=["dist/shared.js","dist/background.js"]`、去 `minimum_chrome_version`、
   加 `browser_specific_settings.gecko`；Safari 去 `minimum_chrome_version`，文档注明需 macOS 转换签名。
   `background.ts` 的 `importScripts` 加 `typeof importScripts === "function"` 守卫。

> 修复的启动问题：`manifest.commands` 的 `suggested_key` 超过 4 个会导致 Chrome 拒载整个扩展
> （报错 `Too many shortcuts specified for 'commands': The maximum is 4`，Playwright 表现为启动 180s 超时）。
> v0.4 只保留 `toggle-translate/toggle-display/toggle-hover/translate-input` 四个快捷键，
> `toggle-meeting` 仍可从弹窗/设置页/命令菜单触发。

### v0.4 验证

- 类型检查/编译：`cd frontend/translate && ./node_modules/.bin/tsc -p tsconfig.json` → 通过（9 个 dist JS）。
- 后端单测：`python3 -m pytest tests/translate_system -q` → **97 passed, 3 skipped**
  （新增 `tests/translate_system/test_ocr_regions.py`、`tests/translate_system/test_browser_packages.py`）。
- 浏览器 E2E：`xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py` → **41 项全部通过**，
  新增：虚线边框/波浪线样式、输入框实时译文浮窗、漫画气泡原位重绘（canvas 非空像素 + 切回原文）、
  WEBTOON 站点适配 + 译本页漫画、Google Meet 同传目标与字幕更新、扫描件 PDF OCR 回填与状态、
  设置页 24+ 样式与适配表摘要（38 站：视频 17 / 漫画 15 / 会议 6）。
- 全量单测：`python3 -m pytest tests -q --ignore=tests/e2e` → **1467 passed, 6 skipped**。

## 6. 已知边界与后续可做

- **会议同传依赖会议自带字幕**：不接入系统/标签页音频做本地语音识别，因此会议未开字幕时无内容可译。
- **站点适配表为精选 38 站**：不是沉浸式 220+/238 全量数据（许可与体积原因），可按 `adapters.ts` 结构继续追加。
- **漫画重绘为 OCR 行级覆盖**：不做生成式去字/背景修复，复杂艺术字气泡可能残留原文字形；旋转/曲面文字不矫正。
- **扫描件 PDF OCR 精度取决于本地 OCR 引擎与语言包**：目前逐页整页识别，手写/低清晰度扫描件效果有限。
- **Firefox/Safari 运行时未在 Linux 实测**：已完成 manifest 适配与打包校验，Firefox 用 `about:debugging`、
  Safari 需 macOS `safari-web-extension-converter` 实机验证。
- **跨设备同步 / 云端翻译源**：Butler 定位本地优先，保持只用本机后端。

验证复现命令：

```bash
# 后端单测
python3 -m pytest tests/translate_system -q

# 浏览器 E2E（Linux 无显示器）
cd <repo> && xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py

# 可选：真实文章覆盖率检查
xvfb-run -a python3 frontend/translate/scripts/check_article.py --url https://paulgraham.com/greatwork.html --out /tmp/art
```
