---
name: 产品宣传片导演
skill_id: promo_video_director
version: 1.2.0
description: 为任意产品制作好莱坞大片质感宣传片：按模板分镜与脚手架生成、真实操作动画、原创配乐、逐帧渲染、成片验收与发布包（封面 / 标题 / 描述），不绑定单一产品。
tags: [宣传片, 产品视频, 好莱坞, 截图动画, 原创配乐, 渲染管线, 封面, 发布文案]
risk: low
keywords:
  - 宣传片
  - 产品视频
  - 产品发布
  - 预告片
  - 好莱坞大片
  - 真实截图
  - 操作动画
  - 原创配乐
  - Playwright
  - ffmpeg
  - 渲染管线
  - promo
  - launch video
  - 封面
  - 发布文案
  - 视频标题
user-invocable: true
---

# 产品宣传片导演（Promo Video Director）

> **一句话**：给任意产品/项目做一部好莱坞大片质感的宣传片——先生成可复用的时间线与项目脚手架，再换入真实截图、操作动画和原创配乐，最后逐帧渲染并按统一标准验收。
>
> 本技能是**通用内置技能**，不是某部片子的专用脚本：Butler 120 秒成片只是 `docs/promo/` 里的一个完整参考案例；新产品默认走通用 `product` 模板，从 `scaffold` 新建自己的项目目录。

## 何时使用

- 为**任意产品**做宣传片：SaaS/软件平台、App、单一功能发布、硬件/实体产品、开源项目介绍等。
- 用户要「产品宣传片 / 发布视频 / 好莱坞大片感预告片 / 带操作动画和 BGM 的演示视频」。
- 已有产品截图、可运行界面或录屏，需要组织成 30–180 秒成片；或旧片需要换产品、换章节、换配乐重制。

**不适用**：只要静态海报/封面图；只要纯录屏剪辑；要求把未实现功能包装成已上线承诺的“宣传”。

## 快速开始（可执行动作）

技能自带 `main.py`，Butler 可直接调用；命令行也可运行：

```bash
# 1) 为新产品生成可直接渲染的脚手架（index.html + README.md + assets/）
python butler_cli.py skill run promo_video_director scaffold \
  --product "Acme Notes" --tagline "让笔记自己会整理" --template product --duration 60 --output promo_acme

# 2) 只生成/调整 Bar 对齐的分镜与配乐段落规划（默认 product 模板，60s）
python butler_cli.py skill run promo_video_director plan \
  --product "Acme Notes" --template saas --duration 60 --output promo_acme/timeline.md

# 3) 验收任意宣传片工程 / 成片（不绑定 docs/promo）
python butler_cli.py skill run promo_video_director check \
  --project_dir promo_acme --video promo_acme/out.mp4 --duration 60

# 4) 成片后生成发布文案包（标题 / 简介 / 带章节时间轴的描述 / 标签 / 封面指引 / 自检清单）
python butler_cli.py skill run promo_video_director publish \
  --product "Acme Notes" --tagline "让笔记自己会整理" --template saas --duration 60 \
  --repo "https://github.com/you/acme" --proof "42 tests; 0 deps" --tags "笔记,效率,开源" \
  --chapters "开场::抓住注意力,产品亮相::一眼看懂,真实演示::动手操作,行动号召::立即试用" \
  --output promo_acme/publish/发布文案.md
```

| action | 说明 | 关键参数 |
| --- | --- | --- |
| `scaffold` / `init` / `new` | 为新产品生成电影感分镜脚手架：1920×1080 舞台、黑边/颗粒/HUD、章节字卡、`window.renderAt(t)`、黑场淡出、README 与验收命令 | `product`（必填）、`tagline`、`output`（默认 `./promo_<slug>`）、`template`、`duration`（默认 60）、`bpm`（112）、`fps`（30）、`chapters`、`bar_weights`、`accent` |
| `plan` / `timeline` / `storyboard` | 生成按小节对齐的章节时间表 + 配乐段落 + 切点 + 合成命令 | `product` / `title`、`template`、`duration`、`bpm`、`fps`、`chapters`、`bar_weights`、`output` |
| `check` / `audit` | 检查任意工程的分镜页面、`renderAt(t)`、占位文案、图片资源；若给成片则检查分辨率/帧率/编码/时长/帧数/响度/真峰值/末帧黑场 | `project_dir`（默认 `.`）、`html`、`video`、`duration`（不给则自动不硬校验）、`fps`、`width`、`height`、`loudness`、`require_audio` |
| `publish` / `release` / `post` | 成片后生成发布文案包：标题（主推 + 备选）、一句话简介、带章节时间轴的完整描述、标签、置顶评论、封面设计指引、发布前自检清单；时间轴按 `plan` 的 Bar 对齐自动生成 | `product`（必填）、`tagline`、`repo`、`proof`（分号分隔）、`disclaimer`、`tags`（逗号分隔）、`features`、`chapters`（可写 `名称::说明`）、`duration`、`bpm`、`fps`、`template`、`output` |
| `help` | 输出用法与模板清单 | — |

**内置章节模板**（都可用 `chapters` 覆盖）：

| template | 适用 | 默认章节结构 |
| --- | --- | --- |
| `product`（默认） | 通用产品/发布介绍 | Hook → 场景痛点 → 产品亮相 → 核心能力×3 → 真实演示 → 差异化 → 信任证据 → CTA |
| `feature` | 单一功能深度演示 | Hook → 旧方式痛点 → 功能亮相 → 真实操作 → 效果对比 → 适用场景 → CTA |
| `saas` | SaaS / 软件平台 | Hook → 工作场景 → 产品亮相 → 核心流程 → 集成安全 → 客户证据 → 开始使用 |
| `hardware` | 硬件 / 实体产品 | Hook → 设计外观 → 核心规格 → 使用场景 → 生态配套 → 可靠性认证 → 发布信息 |
| `butler` | 仅作完整版示例 | Butler 120 秒 12 章（56 小节）参考结构 |

**完整参考案例（仅示例，不是默认路径）**：`docs/promo/`（Butler 120s 成片源码：`promo_full.html`、`music_full.py`、`render_full.py`）。做别的产品时不要改这个目录，用 `scaffold --output <新产品目录>` 新建。

## 核心工作流（七步，逐环验收）

1. **事实盘点，先划红线**
   读产品 README/文档/验收记录，列清「已上线 / 实验性 / 概念设计」。只把可验证事实写进片子；硬件或未量产内容标注「概念设计/规格」，测试数字与仓库一致。
2. **选模板，定章节与节拍**
   先判断产品类型选 `product / feature / saas / hardware`，用 `plan` 或 `scaffold` 生成基线与 `BAR = 4×60/BPM` 时间轴；章节切点永远对齐小节（默认 112 BPM，1 小节 2.142857s）。产品独特结构用 `chapters` + `bar_weights` 自定义。
3. **换入真实素材（要么真实，要么诚实示意）**
   - UI 用真实产品截图或 Playwright 从真实页面/扩展截取；每个卖点至少一张真实截图或一段真实操作。
   - 截图上的打字、点击、确认、撤回用同坐标系浮层动画完成，不 P 假界面；测试占位图（如「词词词」）禁止进成片。
   - 没有实拍图的硬件/概念用 SVG/HTML 蓝图并明确标「概念设计规格」；不盗图、不伪造照片。
4. **确定性分镜动画**
   单页 HTML + `window.renderAt(t)` 纯函数；禁用真实时钟的 CSS 动画。章节用 `display:none` 切换防残留；在真实截图上叠光标轨迹、点击波纹、高亮、状态切换；片尾用黑色遮罩淡出，不用白闪。
5. **原创配乐 + 混音**
   优先原创/可商用；T2M 可用时按其 skill 路由，若版权相似度校验拦截**不重试**，改程序合成原创配乐（112 BPM、按小节编排、强拍对齐切章点）；终混响度约 **-14 LUFS**。
6. **逐帧渲染 → 合成 → 抽帧验收 → 交付**
   用 `scripts/render_frames.py`（Playwright + CDP）导出帧 → ffmpeg H.264/AAC → `check` + 抽帧目检；成片通过媒体卡交付，源码留在产品自己的项目目录。
7. **发布包：封面 + 标题 + 描述**
   成片过检后跑 `publish` 生成 `publish/发布文案.md`（标题候选 / 时间轴描述 / 标签 / 置顶评论 / 自检清单），再按 `references/publish-kit.md` 用图像工具（`image_edit`，参考片头标题帧 + 片尾定格帧 + 真实截图）出横版 1920×1080 与竖版 1080×1920 封面；文案里的数字和声明必须和成片一致。参考实例：`docs/promo/publish/`。

## 路由表（按需读，不要一次全灌进上下文）

| 你要做的事 | 读这篇 |
| --- | --- |
| 新产品如何选模板、写 brief、按模板改造脚手架 | [references/reusable-templates.md](./references/reusable-templates.md) |
| 端到端流程、真实素材采集、渲染/合成命令与踩坑 | [references/workflow.md](./references/workflow.md) |
| 好莱坞质感视觉语言：黑边、颗粒、光晕、字卡、配色、HUD | [references/hollywood-style.md](./references/hollywood-style.md) |
| 真实截图操作动画、光标轨迹、终端/硬件/多面板分镜配方 | [references/motion-recipes.md](./references/motion-recipes.md) |
| 原创配乐合成、T2M 兜底、响度与 ffmpeg 混音 | [references/audio-and-music.md](./references/audio-and-music.md) |
| 合并来源：SkillsMP 宣传片技能 / Remotion 时间线 / seed-music / 风格经验 | [references/external-skills.md](./references/external-skills.md) |
| 交付前验收清单与命令 | [references/qa-checklist.md](./references/qa-checklist.md) |
| 发布包：封面 / 标题 / 描述 / 标签 / 自检 | [references/publish-kit.md](./references/publish-kit.md) |
| 通用逐帧渲染脚本（默认当前目录 `index.html`，60s/30fps） | [scripts/render_frames.py](./scripts/render_frames.py) |

## 三条硬规矩

1. **可复用优先于定制**：默认模板、新项目目录、可配置参数；不要把某个产品的章节名、路径、数字写进默认值里。
2. **真实优先**：真实截图 + 真实操作动画 > 漂亮但虚构的界面；概念设计必须标注，未验证能力不写成已上线承诺；标题/描述里的数字与成片、仓库提交对得上。
3. **先测试后交付**：`renderAt` 预览帧 → 帧数/时长 → 成片抽帧 → 响度/末帧黑场；任一项失败不得宣布完成。

## 维护

- 改行为只改对应 `references/` 章节；新增可复用配方写进 references，不要为每个来源/产品再建一个技能。
- 修改 `SKILL.md` 或 `main.py` 后运行：`python scripts/gen_skill_catalog.py`、`python butler_cli.py skill info promo_video_director`、`pytest -k "skill or promo_video" -q`。
- 参考实现与验收命令见 [references/qa-checklist.md](./references/qa-checklist.md)；成片交付用媒体卡，不要用普通文件链接。
