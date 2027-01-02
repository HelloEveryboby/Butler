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
| 译文样式 | 24 种主题 | 4 种 | ✅ 18 种（含高亮、马克笔、引用、白纸阴影、分割线、模糊学习等） |
| 译文样式细节 | 字号/颜色/边距/自定义 CSS | 仅字号 | ✅ 字号 + 自定义 CSS + 不翻译选择器 |
| 网站规则 | 823 条内置规则 + 用户规则（总译/不译/按站点） | ❌ | ✅ URL 通配规则（自动/从不/双语/仅译文），弹窗一键加、设置页管理 |
| 划词翻译 | 选中即弹气泡、朗读、复制、AI 解释 | 仅右键菜单 + 朗读 | ✅ 选中即译（可关）+ 右键菜单；气泡含原文/译文/朗读/复制/15s 自动收起 |
| 输入框翻译 | 三击空格、替换/保留原文 | 三击空格替换 | ✅ 三击空格 + `Alt+I`，支持替换 / 保留原文双语 |
| 悬停翻译 | 按住快捷键悬停段落即译 | ❌（只有悬停显示已译段） | ✅ 按住 `Alt` 悬停任意段即时译（无需整页开启） |
| 悬停看原文 | 仅译文下悬停显示原文 | ✅ | ✅ 保持（1.5s 自动收回，防布局抖动误触） |
| 页面浮球 | ✅ | ❌ | ✅ 右下角「译」浮球一键开关 |
| iframe / 开放 Shadow DOM | ✅ | ❌ | ✅ 所有 frame 注入 + 递归 ShadowRoot 扫描与 MutationObserver |
| 全文术语一致 | ✅ 术语库 / AI 术语 | ✅ 后端抽取 + 手动术语表 | ✅ 保持；设置页可增删术语（`glossary.list/add/remove`） |
| 多翻译源切换 | ✅ 10+ 引擎 | 仅 CLI 配置 | ✅ 设置页列出并切换主翻译源（`providers.list/select`）+ AI 专家预设（`preset.list/select`） |
| PDF 页内双语 | ✅ 内置 PDF 阅读器 | ❌（只有后端导出） | ✅ 扩展页 `pdf.html`（随包 vendored pdf.js）：逐页懒渲染、段落聚块、原位同色覆盖层、双语/仅译文切换、缩放/翻页、本地文件/拖拽/URL |
| 视频字幕双语 | ✅ 220 个站点 | ❌ | ✅ YouTube / Bilibili / 原生 `<video><track>`：双语覆盖层、顺序、仅译文、学习模式、跟随更新 |
| 图片/漫画翻译 | ✅ OCR + 背景修复 + 叠加，238 个漫画站 | ❌ | ◐ 图片 OCR + 翻译浮层（悬停「译图」按钮 / 右键菜单，走本地 `translate.image`）；漫画气泡级重绘未做 |
| 文档双语导出 | PDF/EPUB/TXT/HTML/字幕等 | 仅 CLI / PWA | ✅ 扩展设置页上传 → 后端 `export.document` → 下载双语文件（PDF/EPUB/TXT/MD/HTML/SRT/VTT） |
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

## 5. 已知边界与后续可做

本次没有追求 1:1 复刻全部 24 种主题与 220+ 站点适配表，以下为明确未做：

- **漫画气泡级重绘**：当前图片翻译是 OCR 全文 + 译文浮层，不做气泡擦除/原位回填；
  可复用后端 OCR 返回的 `words[].bbox` 做 canvas 级覆盖（`translate.image` 已返回 `words` 字段）。
- **扫描件 PDF OCR**：pdf.js 文字层取不到文字（纯图片页）不会触发 OCR；可接 `translate.image` 逐页 OCR。
- **会议同传**（Zoom/Meet/Teams）与 **输入框翻译浮窗**（行内展示译文而非替换/追加）。
- **站点专属适配表**：目前用通用规则 + 智能正文识别；若需要可把 groundtruth 里
  `supportedVideoSubtitleSites` / `supportedMangaSites` 转成站点规则预设（数据在扩展包里，注意许可与体积）。
- **跨设备同步 / 云端翻译源**：Butler 定位本地优先，保持只用本机后端。
- **Firefox / Safari**：manifest 只按 Chromium MV3 验证。

验证复现命令：

```bash
# 后端单测
python3 -m pytest tests/translate_system -q

# 浏览器 E2E（Linux 无显示器）
cd <repo> && xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py

# 可选：真实文章覆盖率检查
xvfb-run -a python3 frontend/translate/scripts/check_article.py --url https://paulgraham.com/greatwork.html --out /tmp/art
```
