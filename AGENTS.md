# Karpathy Guidelines

Behavioral guidelines to reduce common LLM coding mistakes, derived from [Andrej Karpathy's observations](https://x.com/karpathy/status/2015883857489522876) on LLM coding pitfalls.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

# 项目架构职责边界（Butler 专属，所有 AI 模型必读）

> 本文档面向**未来任何接手的 AI 大模型**。换模型时，先读这里，明确「代码该放哪」。

## 目录职责（按此归类，不要混）

| 目录 | 职责 | 什么该放 |
|------|------|----------|
| `butler/core/` | 核心能力、工具、服务 | 底层引擎、工具（spellecher 拼写检查、output_validator 校验、speaking_style 风格、api_key_manager、voice_profiles、memory_migration 等）、服务调度 |
| `skills/` | 面向用户的独立功能（One Folder = One Skill） | 用户主动触发的**功能**：计算器、记账、习惯打卡、文本分析等 |
| `programs/` | 混合语言模块（BHL/HBL） | 用其他语言写的性能/专用模块（C/C++/Go/Rust/TS/JS/Shell…）。**`programs/harness/` 是 Go 写的 Agent 内核**（统一 Loop、事件流、上下文压缩、权限门、bwrap 沙箱）：它是底层能力，不是 skill，也不要搬进 `butler/core/` |
| `package/` | 通用独立包 | 可复用的文档/算法/网络等库 |
| `capabilities/` | 功能清单（自动生成） | 由 `feature_catalog.py` 生成，勿手改 |
| `docs/` | 文档 | 唯一目录是 [`docs/index.md`](docs/index.md)：安装 → `start/`，规范/错误码 → `dev/`，不再维护 → `archive/`；新增必须登记，提交前跑 `python3 scripts/check_docs_links.py` |

## 铁律：不要乱做 skills

1. **核心基础设施能力 ≠ skill。** 拼写检查、内容校验、风格切换、Key 管理、音色、记忆迁移、HBL 这些是**底层工具/能力**，只放 `butler/core/`，**不要**再包一层 skills。
2. **一个功能只放一个地方。** 不要 core 和 skills 重复实现同一件事（职责不清、以后会乱）。
3. **只有「用户可独立使用的功能」才做成 skill**（对话里说「帮我算」「帮我记账」这类），且必须自包含（SKILL.md + 入口）。
4. 判断口诀：**底层能力 → core；用户功能 → skill；其他语言 → programs；可复用库 → package。**

## 换模型时的注意事项

- 新模型先读 `capabilities/CATALOG.md` 快速了解全貌，别重复扫描源码。
- 新增能力先问「这是底层工具还是用户功能」，再决定放 core 还是 skill。
- 不确定时，宁放 core（工具），不随便建 skill。

---

# 踩坑闭环：修了 bug 就留守卫（Pitfall Gate）

> 适用范围：在 Butler 仓库里提交任何代码改动的人或 AI 模型。

1. **每个修掉的坑都要登记**：在 [`docs/pitfalls.toml`](docs/pitfalls.toml) 加一条 `[[pitfall]]`，并绑定守卫。优先级：
   - `guard_kind = "test"`：写一条能复现原问题的 pytest 用例（首选）；
   - `guard_kind = "gate"`：挂到仓库里已有的静态检查脚本（如 `scripts/check_test_quality.py`）；
   - `guard_kind = "rule"`：只能写成文字规矩的，在本文档里放一行锚点（`pitfall:P-YYYY-NNN`）并写清规则。
2. **`fix(...)` 提交必须带踩坑引用**：提交信息末尾加一行 `Pitfall: P-YYYY-NNN`（该条须已 `guarded`）；确认不是会复发的缺陷时写 `Pitfall: none - 原因`。`commit-msg` 钩子会拦（安装：`python3 scripts/install_git_hooks.py`）。
3. **CI 会重跑全部守卫**：`python3 scripts/check_pitfalls.py`。守卫测试被删、被 skip、改到红，CI 直接失败；`open` 超过 14 天只警告不拦。
4. **退役与复发**：长期失效的条目改 `status = "retired"`；退役的坑再次复发，说明守卫不够强——把它改回 `guarded` 并补强守卫，而不是新开一条。
5. 详细流程与示例见 [`docs/PITFALLS.md`](docs/PITFALLS.md)。

## 界面相关铁律

<!-- pitfall:P-2027-003 -->
- **手机端禁止无条件自动聚焦输入框**：窄屏或触屏设备上 `focus()` 会拉起 `visualViewport` 并弹键盘，把顶栏挤出屏幕。只在 `(min-width: 720px) and (pointer: fine)` 时聚焦，且一律 `preventScroll`（对应 `P-2027-003`）。
