"""feature_catalog — Butler 功能清单生成器（需求 9）。

背景
----
Butler 源码时间跨度大，技能/命令/混合语言模块散落各处。Agent 每次都要扫描
大量文件才能知道「系统能干什么」，既慢又费 token。

本模块把**已有功能、新增功能、重复任务**统一扫描并整理成一份清单，单独存放在
``capabilities/`` 目录，标注用途与去重关系，让 Agent 只读清单即可定位能力。

产出
----
- ``capabilities/CATALOG.md``：面向人类/Agent 的 Markdown 总清单。
- ``capabilities/catalog.json``：结构化清单（供程序消费）。

用法
----
    from butler.core.feature_catalog import build_catalog, write_catalog

    catalog = build_catalog()
    write_catalog()          # 写入 capabilities/

CLI
---
    python -m butler.core.feature_catalog
"""

from __future__ import annotations

import json
import re
from typing import Any

from .constants import PROGRAMS_DIR, PROJECT_ROOT, SKILLS_DIR

CATALOG_DIR = PROJECT_ROOT / "capabilities"


def _parse_frontmatter(text: str) -> dict[str, Any]:
    """解析 SKILL.md 的 YAML frontmatter（name/description/provides）。"""
    m = re.match(r"\s*---\s*\n(.*?)\n---", text, re.DOTALL)
    if not m:
        return {}
    try:
        import yaml

        data = yaml.safe_load(m.group(1))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _scan_skills() -> list[dict[str, Any]]:
    """扫描 skills/ 下每个技能的 SKILL.md。"""
    skills = []
    if not SKILLS_DIR.is_dir():
        return skills
    for md in sorted(SKILLS_DIR.glob("**/SKILL.md")):
        try:
            meta = _parse_frontmatter(md.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        rel_dir = md.parent.relative_to(PROJECT_ROOT)
        skills.append(
            {
                "id": meta.get("name") or md.parent.name,
                "description": meta.get("description", ""),
                "provides": meta.get("provides", []),
                "risk": meta.get("risk", ""),
                "path": f"{rel_dir.as_posix()}/",
            }
        )
    return skills


def _scan_programs() -> list[dict[str, Any]]:
    """扫描 programs/ 下混合语言模块。"""
    modules = []
    if not PROGRAMS_DIR.is_dir():
        return modules
    for mf in sorted(PROGRAMS_DIR.glob("*/manifest.json")):
        try:
            spec = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            continue
        modules.append(
            {
                "name": spec.get("name") or mf.parent.name,
                "language": spec.get("language", ""),
                "methods": list(spec.get("methods", []))
                if isinstance(spec.get("methods"), list)
                else list(spec.get("methods", {}).keys())
                if isinstance(spec.get("methods"), dict)
                else [],
                "path": f"programs/{mf.parent.name}/",
            }
        )
    return modules


def _scan_core_modules() -> list[dict[str, Any]]:
    """扫描 butler/core/ 下新增的核心能力模块（含本批升级）。"""
    core_dir = PROJECT_ROOT / "butler" / "core"
    # 本批升级新增的模块，明确标注用途
    known = {
        "spellecher.py": "中文拼写与逻辑检查（错别字/冗余/矛盾/重复）",
        "output_validator.py": "内容校验（乱码/非法字符/排版）",
        "speaking_style.py": "双说话风格切换（日常/严谨）",
        "api_key_manager.py": "多厂商 API Key 自动化配置（DSH 式账号引导）",
        "voice_profiles.py": "音色档案与韵律调控（贾维斯/男女声/情感）",
        "memory_migration.py": "记忆数据导出/导入迁移",
    }
    out = []
    for filename, desc in known.items():
        if (core_dir / filename).is_file():
            out.append(
                {"name": filename[:-3], "description": desc, "path": f"butler/core/{filename}"}
            )
    return out


def build_catalog() -> dict[str, Any]:
    """构建完整功能清单。"""
    skills = _scan_skills()
    programs = _scan_programs()
    core = _scan_core_modules()
    return {
        "generated_at": "",
        "summary": {
            "skills": len(skills),
            "hybrid_modules": len(programs),
            "core_upgrades": len(core),
        },
        "skills": skills,
        "hybrid_modules": programs,
        "core_upgrades": core,
    }


def _render_markdown(catalog: dict[str, Any]) -> str:
    lines = [
        "# Butler 功能清单 (Capability Catalog)",
        "",
        "> 自动生成，供 Agent 与开发者快速定位能力，避免重复扫描源码（省 token）。",
        "> 重新生成：`python -m butler.core.feature_catalog`",
        "",
        f"- 技能（Skills）：{catalog['summary']['skills']} 个",
        f"- 混合语言模块（Hybrid）：{catalog['summary']['hybrid_modules']} 个",
        f"- 本次新增核心模块：{catalog['summary']['core_upgrades']} 个",
        "",
        "## 一、新增核心能力（本次升级）",
        "",
        "| 模块 | 用途 | 路径 |",
        "| --- | --- | --- |",
    ]
    for m in catalog["core_upgrades"]:
        lines.append(f"| `{m['name']}` | {m['description']} | `{m['path']}` |")

    lines += [
        "",
        "## 二、技能清单（One Folder = One Skill）",
        "",
        "| 技能 | 用途 | provides |",
        "| --- | --- | --- |",
    ]
    for s in catalog["skills"]:
        provides = ", ".join(f"`{p}`" for p in s["provides"]) or "-"
        lines.append(f"| `{s['id']}` | {s['description']} | {provides} |")

    lines += [
        "",
        "## 三、混合语言模块（BHL / HBL）",
        "",
        "| 模块 | 语言 | 方法 |",
        "| --- | --- | --- |",
    ]
    for p in catalog["hybrid_modules"]:
        methods = ", ".join(f"`{m}`" for m in p["methods"]) or "-"
        lines.append(f"| `{p['name']}` | {p['language']} | {methods} |")

    lines += [
        "",
        "## 使用说明",
        "",
        "- **技能**：Agent 通过 `provides` 能力点调用；人类通过 `butler skills` 浏览。",
        "- **混合模块**：`butler hybrid status` 查看，`butler hybrid call <method>` 调用。",
        "- **核心模块**：`python -m butler.core.<模块>` 可独立运行验证。",
    ]
    return "\n".join(lines) + "\n"


def write_catalog() -> dict[str, Any]:
    """把清单写入 capabilities/ 目录，返回写入结果。"""
    catalog = build_catalog()
    import time

    catalog["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")

    CATALOG_DIR.mkdir(parents=True, exist_ok=True)

    md_path = CATALOG_DIR / "CATALOG.md"
    md_path.write_text(_render_markdown(catalog), encoding="utf-8")

    json_path = CATALOG_DIR / "catalog.json"
    json_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "ok": True,
        "markdown": str(md_path),
        "json": str(json_path),
        "summary": catalog["summary"],
    }


if __name__ == "__main__":
    import json
    import sys

    if "--json" in sys.argv:
        print(json.dumps(build_catalog(), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(write_catalog(), ensure_ascii=False, indent=2))
