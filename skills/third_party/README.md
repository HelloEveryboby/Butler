# 别人写的技能（third_party）

外部来源（社区 / 他人分享 / 在线安装）的技能统一放在这里，与内置技能同在 `skills/` 目录下，只是分类不同。

- 目录形态：`third_party/<skill_id>/SKILL.md`（可带 `manifest.json`、`main.py` / `__init__.py`）
- 扁平形态：`third_party/<skill_id>.md`
- 通过 `butler skill install`（本地目录 / URL / stdin）或把 zip 丢进 `skills/` 安装的技能会自动落到本目录。
- 与内置技能同名时，内置技能优先（first-wins）。

安装与编写规范见 [`docs/SKILLS_GUIDE.md`](../../docs/SKILLS_GUIDE.md)。
