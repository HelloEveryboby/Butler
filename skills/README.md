# Butler 技能目录

技能只分**两类**，统一放在本目录下：

| 目录 | 分类 | 说明 |
| --- | --- | --- |
| `builtin/` | 内置 | Butler 自带技能，以及 `builtin/core_plugins/` 下的核心插件（常驻加载） |
| `third_party/` | 别人写的 | 外部安装 / 社区贡献的技能（`butler skill install`、手动投放、zip 解压都会落到这里） |

- 技能清单见 [`CATALOG.md`](CATALOG.md)（由 `scripts/gen_skill_catalog.py` 生成）。
- 同名技能以先发现的目录为准：`builtin/` 优先于 `third_party/`。
- 每个技能一个文件夹（`SKILL.md` + 可选 `manifest.json` / `main.py` / `__init__.py`），也可以直接放扁平的 `<name>.md`。
- 插件包（`plugins/<name>/`）导入的 `skills/commands/agents` 来源记为 `plugin:<name>`，归类上仍属「别人写的」。

详细规范见 [`docs/SKILLS_GUIDE.md`](../docs/SKILLS_GUIDE.md) 与 [`docs/dev/SKILL_FRONTMATTER.md`](../docs/dev/SKILL_FRONTMATTER.md)。
