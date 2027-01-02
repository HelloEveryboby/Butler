# 合并来源说明：多个宣传片技能 → 一个 Butler 内置技能

> 本技能不是简单拼接提示词，而是把「宣传片类 skill 的流程骨架 + 程序化时间线 + 真实截图动画 + 原创配乐兜底 + Butler 验收管线」收敛成一套**可执行、可复现、无外部依赖**的内置能力。外部来源只作灵感与出处记录，运行时不需要安装它们。

## 1. 合并映射表

| 来源 | 原本提供什么 | 吸收进本技能的部分 | 落在哪里 |
| --- | --- | --- | --- |
| SkillsMP 宣传片类 skill（`ai-promo-video-maker`、`product-launch-video-skill`、`launch-video-skill` 等） | 从 brief 到 launch video 的流程拆解：卖点提炼 → 分镜/镜头表 → 素材采集 → 剪辑合成 → 发布 | **先定事实与卖点 → 章节时间表 → 每章真实证据 → 渲染验收**的端到端骨架；产品发布片的「钩子—能力证明—收束」叙事 | `SKILL.md` 核心工作流 + `references/workflow.md` + `references/hollywood-style.md` |
| Remotion / programmatic video agent skill 思路 | 用代码定义帧、按 `f(t)` 确定性渲染，可并行/局部重渲染 | **`window.renderAt(t)` 确定性分镜页面** + Playwright CDP 逐帧抓帧；用 HTML/JS 替代 Node/Remotion 工具链，降低环境依赖 | `references/workflow.md` 阶段 3–4 + `scripts/render_frames.py` |
| 豆包 `seed-music-doubao`（T2M 文生音乐） | 文生音乐/配乐能力 | 首选路由与提示词要点；**版权相似度校验拦截后不重试**，降级为 numpy/scipy 程序合成原创配乐 | `references/audio-and-music.md` |
| 个人经验 `promo-video-hollywood-style` | 好莱坞质感 vs 泛 AI 科技演示片；真实操作动画；原创配乐兜底 | 黑边/颗粒/变形光晕/章节卡/HUD/配色/节奏/避坑，以及真实截图操作动画配方 | `references/hollywood-style.md` + `references/motion-recipes.md` |
| Butler 现有截图/Playwright/验收能力 | 真实工作台截图、扩展截图、E2E 与门禁证据 | 素材真实性与概念标注红线、成片技术验收、自动 `check` 动作 | `references/workflow.md` + `references/qa-checklist.md` + `main.py` |
| 多个同类技能拆分经验 | 一个来源一个技能会导致目录膨胀、路由冲突、上下文浪费 | **只保留一个 `promo_video_director`**：`SKILL.md` 只放路由/要点/红线，细节渐进披露进 `references/` | 本技能整体结构 |
| 可复用产品片方法论 | 一次性写死某个产品的章节/路径/文案，换产品就要重做技能 | **通用模板 + `scaffold` 新项目脚手架 + 参数化 `plan/check`**；Butler 仅作 `template=butler` 和 `docs/promo/` 示例 | `references/reusable-templates.md` + `main.py` |

## 2. 外部灵感来源（仅记录，不随包分发源码）

- SkillsMP 中文站：<https://skillsmp.com/zh>
- SkillsMP API 文档：<https://skillsmp.com/zh/docs/api>
- SkillsLLM `ai-promo-video-maker`：<https://skillsllm.com/skill/ai-promo-video-maker>
- `product-launch-video-skill`：<https://github.com/memex-lab/product-launch-video-skill>
- `launch-video-skill`：<https://github.com/Salhasanain/launch-video-skill>
- Remotion agent skills 实践：<https://www.tella.com/blog/how-to-use-remotion-agent-skills-with-claude-code>

> 注意：以上站点内容可能更新或下线；本技能的手册与脚本是自洽的，不依赖联网访问这些链接。若将来发现更好的外部做法，只把**可复用方法**提炼进对应 references，不要新增平行技能目录。

## 3. 被合并掉的「分技能」与边界

- 不再单独建 `ai-promo-video-maker` / `launch-video-skill` / `remotion-video` / `promo-music` 等技能；它们的能力已分别落到：
  - 叙事与流程 → `workflow.md`
  - 视觉风格 → `hollywood-style.md`
  - 操作动画配方 → `motion-recipes.md`
  - 配乐与混音 → `audio-and-music.md`
  - 渲染与验收 → `scripts/render_frames.py`、`main.py`、`qa-checklist.md`
- **边界**：本技能负责「项目宣传片/发布视频」；静态海报、封面图、纯 PPT 汇报视频不走本技能，分别走设计/PPT 技能。
- **代码资产**：本技能内提供通用脚手架（`scaffold`）、通用渲染器（`scripts/render_frames.py`）、通用规划/验收（`main.py`）与手册；Butler 的实战参考实现保留在 `docs/promo/`，仅作完整案例与回归样例。新增产品或升级参考片时，只把可复用经验提炼进 references，不要把某一次成片的私有章节、路径、数字写进默认值。
