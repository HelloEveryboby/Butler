# 内置技能（builtin）

Butler 自带、随仓库分发的技能都放在这里。

- 普通内置技能：`builtin/<skill_id>/`
- 核心插件（启动即常驻加载、享有特权上下文）：`builtin/core_plugins/<plugin_id>/`

新增技能用 `butler/core/skills_admin` 创建时会默认落到本目录。公共规范见 [`docs/SKILLS_GUIDE.md`](../../docs/SKILLS_GUIDE.md)。
