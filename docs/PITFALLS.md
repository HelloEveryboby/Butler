# 踩坑闭环：Pitfall → 守卫 → 闸门

> 目的：把「每次踩坑」变成「下次不可能再踩」的可执行补丁，而不是只写一篇经验文档。
> 登记表：[`docs/pitfalls.toml`](pitfalls.toml)；闸门脚本：[`scripts/check_pitfalls.py`](../scripts/check_pitfalls.py)。

## 一条坑的生命周期

```
踩坑 → 登记（status=open）→ 补守卫（test / gate / rule）→ status=guarded → CI 每次重跑守卫
                                                              ↘ 长期失效 → retired（复发则改回 guarded 并补强）
```

1. **登记**：在 `docs/pitfalls.toml` 末尾加一条：

   ```toml
   [[pitfall]]
   id = "P-2027-004"                     # P-YYYY-NNN，当年递增
   title = "一句话说清是什么坑"
   symptom = "当时的现象（可选）"
   root_cause = "根因（可选）"
   guard_kind = "test"                   # test | gate | rule
   guard = "tests/unit/test_x.py::test_repro"   # 没想好守卫就先留空，status 写 open
   status = "open"
   recorded_at = "2027-01-02"
   ```

2. **补守卫**（三种，按优先级选）：

   | guard_kind | 写什么 | 闸门怎么验 |
   | --- | --- | --- |
   | `test` | `tests/.../test_x.py::test_name`（可带类名 `::TestX::test_name`） | 真跑这个用例：必须 exit 0、有 passed、不能被 skip/deselect |
   | `gate` | `scripts/check_xxx.py` | 真跑脚本：exit 0 才算通过 |
   | `rule` | `AGENTS.md#pitfall:P-YYYY-NNN` | 锚点文本必须仍出现在该文件里（放在 HTML 注释里即可，不打扰阅读） |

   守卫修好后把 `status` 改成 `guarded`。

3. **提交关联**：`fix(...)` 类型的提交信息末尾必须带一行 trailer：

   ```
   fix(ui): 首次引导点清单项后记住 guided，刷新不再重复弹上手清单

   Pitfall: P-2027-002
   ```

   确认不是会复发的缺陷（纯文案、临时开关等）时写：

   ```
   Pitfall: none - 仅文案调整，不涉及行为
   ```

   `commit-msg` 钩子会在本地拦；别人没装钩子时，PR 里 CI 的踩坑闸门仍会重跑全部守卫，审阅时对照提交信息里的 `Pitfall:` 行即可。

4. **自动与周期**：
   - 钩子安装：`python3 scripts/install_git_hooks.py`（同时装 `post-merge` / `post-checkout` 上下文预热和 `commit-msg` 踩坑闸门）。`--check` 看状态，`--uninstall` 卸载。
   - 手动检查：`python3 scripts/check_pitfalls.py`（全量跑守卫）；`--no-run-tests` 只查结构与引用；`--list` 列出全部条目。
   - CI：`.github/workflows/ci.yml` 的 `test` 作业执行 `pytest tests/unit/` 时，`tests/unit/test_pitfall_gate.py::test_repository_guards_pass` 会在仓库里全量执行全部守卫（不需要改 workflow 文件）。
   - `open` 超过 14 天只给 `[warn]`，不拦 CI；`guarded` 守卫失效/被删/被 skip 直接失败。

## 常见问题

- **rebase / cherry-pick 旧提交被钩子拦**：历史提交里没有 `Pitfall:` 行。`git rebase --no-verify` 或 `git commit --no-verify` 可跳过，新提交仍要带。
- **合并提交**：`Merge ...` / `Revert ...` 开头的信息闸门直接放行。
- **守卫测试太慢**：优先写成小粒度的单测；确实只能跑重测试的，放在 `gate` 里并控制耗时（闸门对单个守卫超时 300s）。
- **坑复发了**：如果对应条目不在了（比如历史上有过但被删），把 `P-2027-003` 这类条目恢复；旧条目 `retired` 的，改回 `guarded` 并补强守卫，不要另开新条目。
