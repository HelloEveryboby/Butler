#!/usr/bin/env python3
"""生成技能目录 skills/CATALOG.md（供 butler skills 与文档站使用）。

用法:
    python scripts/gen_skill_catalog.py           # 生成并打印统计
    python scripts/gen_skill_catalog.py --check   # 仅检查是否需要重新生成 (CI 用)

解析规则（与 docs/dev/SKILL_FRONTMATTER.md 规范一致）：
    1. SKILL.md 的 YAML front-matter 中的 name / description / tags 优先；
    2. 缺失时降级：首个 `# 标题` 作为名称，首个正文段落作为描述。
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"
OUTPUT = SKILLS_DIR / "CATALOG.md"


def parse_skill_md(path: Path) -> dict:
    """解析 SKILL.md，返回 {name, description, tags}（尽力而为）。"""
    info = {"name": path.parent.name, "description": "", "tags": []}
    try:
        content = path.read_text(encoding="utf-8")
    except Exception:
        return info

    # 1) YAML front-matter
    fm = {}
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            try:
                import yaml

                fm = yaml.safe_load(parts[1]) or {}
            except Exception:
                # 降级：key: value 逐行解析
                for line in parts[1].splitlines():
                    m = re.match(r"^(\w[\w-]*)\s*:\s*(.+)$", line.strip())
                    if m:
                        fm[m.group(1)] = m.group(2).strip()
            body = parts[2]
        else:
            body = content
    else:
        body = content

    if isinstance(fm, dict):
        info["name"] = str(fm.get("name") or info["name"])
        info["description"] = str(fm.get("description") or "")
        tags = fm.get("tags") or []
        info["tags"] = [str(t) for t in tags] if isinstance(tags, list) else [str(tags)]

    # 2) 降级：首个标题 + 首个段落
    if not info["description"]:
        lines = [line.strip() for line in body.splitlines()]
        heading = next((line.lstrip("# ").strip() for line in lines if line.startswith("#")), "")
        if heading and not fm.get("name"):
            info["name"] = heading
        para = []
        for line in lines:
            if line.startswith("#") or line.startswith("```") or line.startswith("|"):
                if para:
                    break
                continue
            if line.strip():
                para.append(line)
            elif para:
                break
        info["description"] = " ".join(para)[:120]

    return info


CATEGORY_LABELS = {"builtin": "内置", "third_party": "别人写的"}
IGNORED_MD = {"readme.md", "index.md", "skill.md", "catalog.md", "changelog.md"}


def _skill_category(path: Path) -> str:
    """按所在子目录判定分类：skills/builtin -> 内置，skills/third_party -> 别人写的。"""
    try:
        rel = path.resolve().relative_to(SKILLS_DIR.resolve())
        return rel.parts[0] if rel.parts else "third_party"
    except ValueError:
        return "third_party"


def _iter_skill_files():
    """扫描 skills/builtin 与 skills/third_party 下的技能（目录 bundle + 顶层扁平 .md）。"""
    yield from sorted(SKILLS_DIR.glob("**/SKILL.md"))
    # 兼容扁平 .md 技能（直接放在 builtin/ 或 third_party/ 下）
    for md in sorted(SKILLS_DIR.glob("*/*.md")):
        if md.name.lower() in IGNORED_MD or md.name == "CATALOG.md":
            continue
        yield md


def build_catalog() -> str:
    skills = []
    for skill_file in _iter_skill_files():
        info = parse_skill_md(skill_file)
        info["category"] = _skill_category(skill_file)
        skills.append(info)

    rows = []
    for s in sorted(skills, key=lambda x: (x["category"], x["name"].lower())):
        cat = CATEGORY_LABELS.get(s["category"], s["category"])
        tags = " ".join(f"`{t}`" for t in s["tags"]) if s["tags"] else "—"
        desc = s["description"].replace("|", "\\|") or "—"
        rows.append(f"| **{s['name']}** | {cat} | {desc} | {tags} |")

    n_builtin = sum(1 for s in skills if s["category"] == "builtin")
    n_third = len(skills) - n_builtin

    return f"""# 📖 Butler 技能目录（自动生成）

> ⚠️ 本文件由 `scripts/gen_skill_catalog.py` 自动生成，请勿手动编辑。
> 重新生成：`python scripts/gen_skill_catalog.py` 或 `butler skills catalog`
>
> 调用方式：`butler skill info <技能名>` 查看详情 / `butler skill run <技能名>` 运行

共 **{len(skills)}** 个技能（内置 {n_builtin} + 别人写的 {n_third}），统一放在 `skills/` 下：

- `skills/builtin/` —— 内置技能
- `skills/third_party/` —— 别人写的技能

| 技能 | 分类 | 说明 | 标签 |
| :--- | :--- | :--- | :--- |
{chr(10).join(rows)}

---

想写自己的技能？别人写的技能放 `skills/third_party/`，一个文件夹 = 一个技能，参考 **[SKILL_FRONTMATTER 规范](../docs/dev/SKILL_FRONTMATTER.md)** 与 [贡献指南](../docs/SKILLS_GUIDE.md)。
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 skills/CATALOG.md")
    parser.add_argument("--check", action="store_true", help="仅检查是否需要重新生成")
    args = parser.parse_args()

    content = build_catalog()
    if args.check:
        old = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if old != content:
            print("❌ skills/CATALOG.md 已过期，请运行: python scripts/gen_skill_catalog.py")
            sys.exit(1)
        print("✅ skills/CATALOG.md 是最新的")
        return

    OUTPUT.write_text(content, encoding="utf-8")
    n = content.count("\n| **")
    print(f"✅ 已生成 {OUTPUT.relative_to(ROOT)}（{n} 个技能）")


if __name__ == "__main__":
    main()
