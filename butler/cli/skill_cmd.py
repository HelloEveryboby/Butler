import argparse
import importlib
import importlib.util
import json
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from butler.core.skill_registry import (
    ACCESS_LEVEL_INFO,
    discover_skills,
    get_project_root,
    get_skills_dir,
    load_all_skills,
    load_skill_metadata,
    read_skill_contents,
)

logger = logging.getLogger("SkillCLI")

IS_TTY = sys.stdout.isatty()
HAS_COLOR = IS_TTY and not os.environ.get("NO_COLOR")
TERM_WIDTH = shutil.get_terminal_size((120, 24)).columns


class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"
    BG_RED = "\033[41m"
    BG_GREEN = "\033[42m"
    BG_BLUE = "\033[44m"
    BG_GRAY = "\033[100m"


def _c(text: str, *codes: str) -> str:
    if not HAS_COLOR:
        return text
    return "".join(codes) + text + C.RESET


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


# ── Linux-style commands ──────────────────────────────────────────


def cmd_list(args) -> int:
    all_skills = load_all_skills()

    if getattr(args, "type", None) == "user":
        filtered = [(s, p, m) for s, p, m in all_skills if m.get("access_level") == "user"]
    elif getattr(args, "type", None) == "agent":
        filtered = [(s, p, m) for s, p, m in all_skills if m.get("access_level") == "agent"]
    else:
        filtered = all_skills

    if getattr(args, "format", False):
        output = []
        for sid, path, meta in filtered:
            output.append(
                {
                    "id": sid,
                    "name": meta.get("name", sid),
                    "version": meta.get("version", ""),
                    "description": meta.get("description", ""),
                    "access_level": meta.get("access_level", "agent"),
                    "category": meta.get(
                        "category",
                        "third_party" if meta.get("source", "builtin") != "builtin" else "builtin",
                    ),
                    "source": meta.get("source", "builtin"),
                    "model_invocable": meta.get("model_invocable", True),
                    "user_invocable": meta.get("user_invocable", True),
                    "path": str(path),
                }
            )
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0

    if not filtered:
        label = {"user": "可调用", "agent": "Agent"}.get(getattr(args, "type", None), "")
        print(_c("⚠ 未发现任何" + label + "技能。", C.YELLOW))
        return 0

    user_skills = [(s, p, m) for s, p, m in filtered if m.get("access_level") == "user"]
    agent_skills = [(s, p, m) for s, p, m in filtered if m.get("access_level") == "agent"]

    if getattr(args, "quiet", False):
        for sid, _, _ in filtered:
            print(sid)
        return 0

    if getattr(args, "long", False):
        return _list_long(user_skills, agent_skills)

    return _list_table(user_skills, agent_skills)


def _list_table(user_skills, agent_skills) -> int:
    col_id = max(
        max(len(s) for s, _, _ in user_skills + agent_skills)
        if user_skills or agent_skills
        else [0],
        20,
    )
    col_id = min(col_id, 30)
    col_ver = 8
    col_desc = max(20, TERM_WIDTH - col_id - col_ver - 18)

    print(_c("One Folder = One Skill  |  Butler 技能注册中心", C.BOLD, C.CYAN))
    print()

    if user_skills:
        tag = _c("USER", C.BG_GREEN, C.WHITE)
        print(f"  {tag}  {_c('可调用技能 - 用户可直接使用', C.BOLD)}")
        print(f"  {'─' * (TERM_WIDTH - 4)}")
        for sid, _path, meta in user_skills:
            ver = _truncate(str(meta.get("version", "")), col_ver)
            desc = _truncate(meta.get("description", "无描述"), col_desc)
            actions = meta.get("actions", [])
            action_str = _c(" [" + ",".join(actions) + "]", C.CYAN) if actions else ""
            print(
                f"  {_c('🐍', C.GREEN)}  {_c(_truncate(sid, col_id), C.BOLD)}  {_c(ver, C.DIM)}  {desc}{action_str}"
            )
        print()

    if agent_skills:
        tag = _c("AGENT", C.BG_BLUE, C.WHITE)
        print(f"  {tag}  {_c('Agent 技能 - 仅供 AI 大模型使用', C.BOLD)}")
        print(f"  {'─' * (TERM_WIDTH - 4)}")
        for sid, _path, meta in agent_skills:
            ver = _truncate(str(meta.get("version", "")), col_ver)
            desc = _truncate(meta.get("description", "无描述"), col_desc)
            keywords = meta.get("keywords", [])
            kw_str = _c(" [" + ",".join(keywords[:3]) + "]", C.DIM) if keywords else ""
            print(
                f"  {_c('📖', C.BLUE)}  {_c(_truncate(sid, col_id), C.BOLD)}  {_c(ver, C.DIM)}  {desc}{kw_str}"
            )
        print()

    total = len(user_skills) + len(agent_skills)
    parts = []
    if user_skills:
        parts.append(_c(f"🐍 {len(user_skills)} 可调用", C.GREEN))
    if agent_skills:
        parts.append(_c(f"📖 {len(agent_skills)} Agent", C.BLUE))
    parts.insert(0, str(total))
    summary = "  |  ".join(parts)
    print(f"  {_c('TOTAL', C.DIM)}  {summary}")
    print(
        f"  {_c('list --help', C.DIM)}  显示更多选项  |  {_c('run <id>', C.DIM)}  运行技能  |  {_c('info <id>', C.DIM)}  查看详情"
    )
    return 0


def _list_long(user_skills, agent_skills) -> int:
    def _print_group(title, color_code, skills, details_fn):
        if not skills:
            return
        print(_c(f"\n  ╔══ {title} ══╗", color_code, C.BOLD))
        print(_c(f"  ╠{'═' * (TERM_WIDTH - 8)}╣", color_code))
        for sid, _path, meta in skills:
            print(
                _c("  ║ ", color_code)
                + _c(f" {sid} ", C.BOLD)
                + _c(f" v{meta.get('version', '?')} ", C.DIM)
            )
            for k, v in details_fn(meta):
                if v:
                    print(_c(f"  ║   {k:<10} ", C.DIM) + f"{v}")
            print(_c(f"  ╠{'─' * (TERM_WIDTH - 8)}╣", color_code))
        print()

    _print_group(
        "🐍  可调用技能 (USER)",
        C.GREEN,
        user_skills,
        lambda m: [
            ("名称", m.get("name", "")),
            ("描述", m.get("description", "")),
            ("动作", ", ".join(m.get("actions", []))),
            ("入口", m.get("entry_file", "")),
            (
                "分类",
                {"builtin": "内置", "third_party": "别人写的"}.get(
                    m.get("category", "third_party"), m.get("category", "")
                ),
            ),
            ("来源", m.get("source", "builtin")),
            ("路径", m.get("path", "")),
        ],
    )

    _print_group(
        "📖  Agent 技能 (AGENT)",
        C.BLUE,
        agent_skills,
        lambda m: [
            ("名称", m.get("name", "")),
            ("描述", m.get("description", "")),
            ("关键词", ", ".join(m.get("keywords", []))),
            ("格式", m.get("format", "")),
            (
                "分类",
                {"builtin": "内置", "third_party": "别人写的"}.get(
                    m.get("category", "third_party"), m.get("category", "")
                ),
            ),
            ("来源", m.get("source", "builtin")),
            ("路径", m.get("path", "")),
        ],
    )

    total = len(user_skills) + len(agent_skills)
    print(f"  {total} 个技能 ({len(user_skills)} 可调用 + {len(agent_skills)} Agent)")
    return 0


def cmd_run(args) -> int:
    skills = discover_skills()
    skill_id = args.skill_id

    if skill_id not in skills:
        print(_c(f"❌ 技能 '{skill_id}' 未找到", C.RED), file=sys.stderr)
        available = sorted(skills.keys())
        if len(available) <= 10:
            print(f"  可用技能: {', '.join(available)}", file=sys.stderr)
        else:
            print(
                f"  可用技能 ({len(available)} 个): python butler_cli.py skill list",
                file=sys.stderr,
            )
        return 1

    skill_path = skills[skill_id]
    meta = load_skill_metadata(skill_id, skill_path)
    access_level = meta.get("access_level", "agent")
    action = getattr(args, "skill_action", "run") or "run"

    if not meta.get("user_invocable", True):
        print(
            _c(f"❌ 技能 '{skill_id}' 声明了 user-invocable: false，禁止用户直接调用", C.RED),
            file=sys.stderr,
        )
        return 2

    if access_level == "agent":
        info = ACCESS_LEVEL_INFO["agent"]
        print(_c(f"\n❌ 技能 '{skill_id}' 是 {info['label']} 技能", C.RED), file=sys.stderr)
        print(f"  类型: {_c(info['description'], C.DIM)}", file=sys.stderr)
        print("  无法直接运行，请通过 AI 对话使用。", file=sys.stderr)
        print(
            f"  查看指令: {_c(f'python butler_cli.py skill info {skill_id}', C.CYAN)}",
            file=sys.stderr,
        )
        print(f"  转为手动技能: 在 {skill_path} 中添加 main.py 或 __init__.py", file=sys.stderr)
        return 2

    entry_file = meta.get("entry_file")
    if not entry_file:
        print(_c(f"⚠ 技能 '{skill_id}' 无 Python 入口", C.YELLOW), file=sys.stderr)
        print("  这是纯指令集技能 (SKILL.md only)，仅支持 AI 调用。", file=sys.stderr)
        print("  如需独立运行，请在技能目录下添加 main.py 或 __init__.py。", file=sys.stderr)
        return 2

    if not getattr(args, "quiet", False):
        print(_c(f"▶ 运行: {skill_id} (action={action})", C.BOLD, C.GREEN))
        print(_c(f"  路径: {skill_path}", C.DIM))

    extra_params = {}
    raw_params = getattr(args, "params", None)
    if raw_params:
        i = 0
        while i < len(raw_params):
            arg = raw_params[i]
            if arg.startswith("--"):
                key = arg[2:]
                if i + 1 < len(raw_params) and not raw_params[i + 1].startswith("--"):
                    extra_params[key] = raw_params[i + 1]
                    i += 2
                else:
                    extra_params[key] = True
                    i += 1
            else:
                i += 1

    sys.path.insert(0, str(get_project_root()))

    result = None
    if not getattr(args, "iso", False):
        result = _try_run_direct(skill_id, skill_path, entry_file, action, extra_params, meta)

    if result is None:
        result = _try_run_skill_manager(skill_id, action, extra_params)

    if result is None:
        result = _try_run_isolated(skill_id, skill_path, entry_file, action, extra_params)

    if result is None or result is False:
        print(_c("❌ 技能运行失败", C.RED), file=sys.stderr)
        return 1

    if isinstance(result, dict) and result.get("status") == "pending_confirmation":
        print(_c(f"⚠ 需要确认: {result.get('message', '')}", C.YELLOW))
        return 0

    if getattr(args, "format", False) or getattr(args, "output", None):
        if isinstance(result, (dict, list)):
            output_text = json.dumps(result, ensure_ascii=False, indent=2)
        elif result is None:
            output_text = ""
        else:
            output_text = str(result)
        if getattr(args, "output", None):
            out_path = args.output
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(output_text)
            print(_c(f"✅ 结果已写入 {out_path}", C.GREEN))
        else:
            print(output_text)
    else:
        _print_result_nice(result)

    return 0


def cmd_info(args) -> int:
    skills = discover_skills()
    skill_id = args.skill_id

    if skill_id not in skills:
        print(_c(f"❌ 技能 '{skill_id}' 未找到", C.RED), file=sys.stderr)
        print(f"  可用技能: {', '.join(sorted(skills.keys()))}", file=sys.stderr)
        return 1

    skill_path = skills[skill_id]
    meta = load_skill_metadata(skill_id, skill_path)
    access_level = meta.get("access_level", "agent")
    source = meta.get("source", "builtin")

    contents = read_skill_contents(skill_path)

    if getattr(args, "format", False):
        output = {
            "id": skill_id,
            "name": meta.get("name", skill_id),
            "version": meta.get("version", "N/A"),
            "author": meta.get("author", "N/A"),
            "access_level": access_level,
            "category": meta.get("category", "builtin" if source == "builtin" else "third_party"),
            "description": meta.get("description", "无描述"),
            "source": source,
            "model_invocable": meta.get("model_invocable", True),
            "user_invocable": meta.get("user_invocable", True),
            "path": str(skill_path),
            "entry_file": meta.get("entry_file"),
            "actions": meta.get("actions", []),
            "keywords": meta.get("keywords", []),
            "provides": meta.get("provides", []),
            "requires": meta.get("requires", {}),
            "has_python": meta.get("has_python", False),
            "skill_md_content": contents[:2000] if contents else "",
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0

    print(
        _c(
            f"┌─ 技能详情: {skill_id} {'─' * max(0, TERM_WIDTH - 22 - len(skill_id))}",
            C.BOLD,
            C.CYAN,
        )
    )

    tag_color = C.GREEN if access_level == "user" else C.BLUE
    tag_label = "🐍 可调用 (USER)" if access_level == "user" else "📖 Agent (AGENT)"
    print(f"│  {_c('类型', C.DIM)}: {_c(tag_label, tag_color, C.BOLD)}")

    category_label = {"builtin": "内置", "third_party": "别人写的"}.get(
        meta.get("category") or ("builtin" if source == "builtin" else "third_party"),
        meta.get("category", ""),
    )
    rows = [
        ("名称", meta.get("name", skill_id)),
        ("版本", meta.get("version", "N/A")),
        ("作者", meta.get("author", "N/A")),
        ("格式", meta.get("format", "unknown")),
        ("分类", f"{category_label} ({meta.get('category', 'third_party')})"),
        ("来源", source),
        ("描述", meta.get("description", "无描述")),
        ("路径", str(skill_path)),
        (
            "模型可见",
            "是" if meta.get("model_invocable", True) else "否 (disable-model-invocation)",
        ),
        ("用户可调用", "是" if meta.get("user_invocable", True) else "否 (user-invocable: false)"),
    ]
    if meta.get("entry_file"):
        rows.append(("入口", meta["entry_file"]))
    else:
        rows.append(("入口", _c("(无 Python 入口)", C.DIM)))

    for label, value in rows:
        print(f"│  {_c(f'{label:<8}', C.DIM)} {value}")

    actions = meta.get("actions", [])
    if actions:
        print(f"│  {_c('动作', C.DIM)}   {', '.join(actions)}")

    keywords = meta.get("keywords", [])
    if keywords:
        print(f"│  {_c('关键词', C.DIM)} {', '.join(keywords)}")

    provides = meta.get("provides", [])
    if provides:
        print(f"│  {_c('提供', C.DIM)}   {', '.join(provides)}")

    requires = meta.get("requires", {})
    if requires:
        req_str = json.dumps(requires, ensure_ascii=False)
        print(f"│  {_c('依赖', C.DIM)}   {req_str}")

    tools = meta.get("tools", [])
    if tools:
        print(f"│  {_c('工具', C.DIM)}   {', '.join(tools)}")

    if contents:
        preview = contents[: getattr(args, "preview", 600)]
        print("│")
        print(f"│  {_c('SKILL.md 指令预览:', C.BOLD)}")
        for line in preview.split("\n"):
            print(f"│  {line}")
        if len(contents) > len(preview):
            print(f"│  {_c(f'... ({len(contents)} 字符总, 已截断)', C.DIM)}")

    print(f"└{'─' * (TERM_WIDTH - 2)}")

    print()
    if access_level == "user":
        print(_c("  ▶ 运行", C.GREEN) + f": python butler_cli.py skill run {skill_id} [action]")
        print(_c("  💬 Chat", C.CYAN) + f": /skill {skill_id} [action]")
    else:
        print(_c("  ℹ  ", C.YELLOW) + " 此技能是 Agent 技能，仅能通过 AI 对话使用。")
        print("     AI 会自动读取 SKILL.md 指令来完成任务。")
        print(_c("  🔧 转换", C.BLUE) + f": 在 {skill_path} 中添加 main.py 或 __init__.py")
    return 0


def cmd_run_shell(args) -> int:
    if args.skill_id == "help":
        _print_man_page()
        return 0
    return cmd_run(args)


def cmd_uninstall(args) -> int:
    """移除安装到 Butler 原生 skills/ 目录的技能。"""
    skills = discover_skills()
    skill_id = args.skill_id
    if skill_id not in skills:
        print(_c(f"❌ 技能 '{skill_id}' 未找到", C.RED), file=sys.stderr)
        return 1

    skill_path = skills[skill_id]
    meta = load_skill_metadata(skill_id, skill_path)
    source = meta.get("source", "builtin")
    if source not in ("builtin", "third_party"):
        print(
            _c(
                f"❌ 技能 '{skill_id}' 来自插件/外部源 ({source})，不能在此卸载。",
                C.RED,
            ),
            file=sys.stderr,
        )
        print(
            "  外部目录技能请直接删除来源文件；插件技能请使用: python butler_cli.py plugin remove <plugin>",
            file=sys.stderr,
        )
        return 1

    if not skill_path.is_dir():
        print(_c(f"❌ 仅支持卸载目录形式的技能: {skill_path}", C.RED), file=sys.stderr)
        return 1

    import shutil

    shutil.rmtree(skill_path)
    print(_c(f"✅ 已卸载技能: {skill_id}", C.GREEN))
    print(f"  路径: {skill_path}")
    return 0


def cmd_roots(args) -> int:
    """列出技能发现根目录与优先级。"""
    from butler.core.skill_registry import resolve_skill_roots

    roots = resolve_skill_roots()
    if getattr(args, "format", False):
        print(
            json.dumps(
                [
                    {
                        "rank": r["rank"],
                        "source": r["source"],
                        "kind": r["kind"],
                        "path": str(r["path"]),
                        "exists": Path(r["path"]).is_dir(),
                    }
                    for r in roots
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(_c("技能发现根目录 (按优先级 first-wins)", C.BOLD, C.CYAN))
    print(f"  {'RANK':<5} {'来源':<18} {'类型':<9} 路径")
    print(f"  {'─' * (TERM_WIDTH - 4)}")
    for r in roots:
        exists = Path(r["path"]).is_dir()
        mark = _c("✓", C.GREEN) if exists else _c("-", C.DIM)
        print(f"  {r['rank']:<5} {r['source']:<18} {r['kind']:<9} {mark} {r['path']}")
    return 0


def cmd_install(args) -> int:
    """从本地路径、远程 URL 或 stdin 安装技能。"""
    import re

    import requests

    url = getattr(args, "url", None)
    local_path = getattr(args, "path", None)
    use_stdin = getattr(args, "stdin", False)

    # 自动检测管道: 无 --url / --path 且 stdin 非 TTY → 从 stdin 读取
    if not url and not local_path and not use_stdin and not sys.stdin.isatty():
        use_stdin = True

    if not url and not local_path and not use_stdin:
        print(
            _c(
                "❌ 请指定 --url <SKILL.md URL> 或 --path <本地目录>，或通过管道传入 SKILL.md 内容",
                C.RED,
            ),
            file=sys.stderr,
        )
        print(
            _c("  用法: curl -fsSL https://xxx/SKILL.md | butler skill install", C.DIM),
            file=sys.stderr,
        )
        return 1

    # 别人写的技能统一落到 skills/third_party/
    skills_dir = get_skills_dir() / "third_party"
    skills_dir.mkdir(parents=True, exist_ok=True)

    # ═══════════════════════════════════════════════════════
    #  分支 A: 本地目录安装（直接复制，不走 SKILL.md 解析）
    # ═══════════════════════════════════════════════════════
    if local_path:
        src = Path(local_path).resolve()
        if not src.exists():
            print(_c(f"❌ 路径不存在: {src}", C.RED), file=sys.stderr)
            return 1
        if not src.is_dir():
            print(_c(f"❌ 不是目录: {src}", C.RED), file=sys.stderr)
            return 1

        skill_name = src.name
        target_dir = skills_dir / skill_name

        if target_dir.exists() and not getattr(args, "force", False):
            print(_c(f"❌ 技能 '{skill_name}' 已存在，使用 --force 覆盖", C.RED), file=sys.stderr)
            return 1

        import shutil

        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.copytree(src, target_dir)
        print(_c(f"📥 已从本地安装: {src} → {target_dir}", C.GREEN))

        skill_version = "1.0.0"
        # 注册
        _register_skill(skill_name, skill_version)
        _print_install_summary(skill_name, target_dir)
        return 0

    # ═══════════════════════════════════════════════════════
    #  分支 B: 远程 URL 或 stdin 安装
    # ═══════════════════════════════════════════════════════
    skill_md_content = None
    source_url = None

    # 从 stdin 读取
    if use_stdin:
        print(_c("📥 正在从 stdin 读取 SKILL.md ...", C.BOLD, C.CYAN), flush=True)
        skill_md_content = sys.stdin.read()
        if not skill_md_content.strip():
            print(_c("❌ stdin 为空，未收到任何内容。", C.RED), file=sys.stderr)
            return 1

    # 从远程 URL 下载
    elif url:
        if url in ("-", "/dev/stdin"):
            print(_c("📥 正在从 stdin 读取 SKILL.md ...", C.BOLD, C.CYAN), flush=True)
            skill_md_content = sys.stdin.read()
            if not skill_md_content.strip():
                print(_c("❌ stdin 为空，未收到任何内容。", C.RED), file=sys.stderr)
                return 1
        else:
            source_url = url
            print(_c(f"📥 正在从远程下载技能: {url}", C.BOLD, C.CYAN), flush=True)
            try:
                resp = requests.get(url, timeout=60, headers={"User-Agent": "Butler/2.0"})
                resp.raise_for_status()
                skill_md_content = resp.text
            except requests.exceptions.Timeout:
                print(_c("❌ 下载超时 (60s)，请检查网络或 URL。", C.RED), file=sys.stderr)
                return 1
            except requests.exceptions.ConnectionError:
                print(_c(f"❌ 无法连接到 {url}", C.RED), file=sys.stderr)
                return 1
            except requests.exceptions.HTTPError as e:
                print(_c(f"❌ HTTP 错误: {e}", C.RED), file=sys.stderr)
                return 1
            except Exception as e:
                print(_c(f"❌ 下载失败: {e}", C.RED), file=sys.stderr)
                return 1

    # ── 解析 YAML frontmatter ──
    skill_name = None
    skill_version = "1.0.0"
    skill_desc = ""

    if skill_md_content.startswith("---"):
        parts = skill_md_content.split("---", 2)
        if len(parts) >= 3:
            try:
                import yaml

                frontmatter = yaml.safe_load(parts[1]) or {}
                skill_name = frontmatter.get("name") or frontmatter.get("id")
                skill_version = frontmatter.get("version", "1.0.0")
                skill_desc = frontmatter.get("description", "")
            except Exception as exc:
                logger.debug("解析 SKILL.md frontmatter 失败，回退到默认元数据: %s", exc)

    # 从 URL 推断名称
    if not skill_name and source_url:
        parsed = re.sub(r"https?://", "", source_url)
        parts = parsed.rstrip("/").split("/")
        candidates = [p for p in parts if p and not p.endswith(".md") and "." not in p]
        if candidates:
            skill_name = candidates[-1]
        else:
            skill_name = parts[0].replace(".", "_") if parts else "remote_skill"

    if not skill_name:
        skill_name = "remote_skill"

    # 规范化名称
    skill_name = re.sub(r"[^a-zA-Z0-9_-]", "_", skill_name).strip("_").lower()
    if not skill_name:
        skill_name = "remote_skill"

    target_dir = skills_dir / skill_name

    # 已存在处理：版本比较
    if target_dir.exists():
        if getattr(args, "force", False):
            import shutil

            shutil.rmtree(target_dir)
            print(_c(f"🗑  已强制覆盖: {skill_name}", C.YELLOW))
        else:
            # 读取已安装技能的版本
            existing_version = _read_installed_version(target_dir)
            cmp = _compare_version(skill_version, existing_version)

            if cmp > 0:
                # 新版本更高 → 更新
                import shutil

                shutil.rmtree(target_dir)
                print(
                    _c(
                        f"⬆  检测到新版本: {existing_version} → {skill_version}，正在更新...",
                        C.GREEN,
                    )
                )
            elif cmp == 0:
                # 版本相同 → 跳过
                print(
                    _c(
                        f"⏭  技能 '{skill_name}' 已存在且版本相同 (v{skill_version})，跳过安装。",
                        C.YELLOW,
                    )
                )
                print(_c("     使用 --force 强制覆盖。", C.DIM))
                return 0
            else:
                # 新版本更低 → 跳过，防止降级
                print(
                    _c(
                        f"⏭  技能 '{skill_name}' 已存在更高版本 (v{existing_version})，拒绝降级到 v{skill_version}。",
                        C.YELLOW,
                    )
                )
                print(_c("     使用 --force 强制覆盖。", C.DIM))
                return 0

    target_dir.mkdir(parents=True, exist_ok=True)

    # 写入 SKILL.md
    (target_dir / "SKILL.md").write_text(skill_md_content, encoding="utf-8")
    print("  ✅ SKILL.md 已写入")

    # manifest.json: URL 模式尝试下载，否则自动生成
    if source_url:
        base_url = source_url.rsplit("/", 1)[0] + "/"
        manifest_url = base_url + "manifest.json"
        try:
            m_resp = requests.get(manifest_url, timeout=10, headers={"User-Agent": "Butler/2.0"})
            if m_resp.status_code == 200:
                (target_dir / "manifest.json").write_text(m_resp.text, encoding="utf-8")
                print("  ✅ manifest.json 已同步下载")
            else:
                _generate_manifest(target_dir, skill_name, skill_version, skill_desc)
                print("  ✅ manifest.json 已自动生成")
        except Exception:
            _generate_manifest(target_dir, skill_name, skill_version, skill_desc)
            print("  ✅ manifest.json 已自动生成")
    else:
        _generate_manifest(target_dir, skill_name, skill_version, skill_desc)
        print("  ✅ manifest.json 已自动生成")

    # 注册
    _register_skill(skill_name, skill_version)
    _print_install_summary(skill_name, target_dir)
    return 0


def _register_skill(skill_name: str, skill_version: str):
    """注册技能到 PackageRegistry。"""
    try:
        from butler.package_runtime.loader import PackageLoader

        loader = PackageLoader()
        existing = loader.registry.get_package_status(skill_name)
        if not existing:
            loader.registry.register(skill_name, skill_version, "active")
            print("  ✅ 已注册到 PackageRegistry")
        else:
            print("  ℹ  已存在于 PackageRegistry，跳过注册")
    except Exception as e:
        print(f"  ⚠  注册到 PackageRegistry 失败 (非致命): {e}", file=sys.stderr)


def _print_install_summary(skill_name: str, target_dir: Path):
    """输出安装完成摘要。"""
    print()
    print(_c("🎉 技能安装完成!", C.BOLD, C.GREEN))
    print(f"  名称:  {_c(skill_name, C.BOLD)}")
    print(f"  路径:  {target_dir}")
    print(f"  使用:  python butler_cli.py skill info {skill_name}")
    print(f"         python butler_cli.py skill run {skill_name}")


def _generate_manifest(target_dir: Path, name: str, version: str, description: str):
    """为远程下载的技能自动生成 manifest.json。"""
    manifest = {
        "name": name,
        "version": version,
        "type": "skill",
        "description": description or f"远程安装的技能: {name}",
        "permissions": [],
        "entry": "SKILL.md",
        "dependencies": {},
    }
    (target_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def _read_installed_version(skill_dir: Path) -> str:
    """读取已安装技能的版本号。优先从 SKILL.md frontmatter 读取，其次 manifest.json。"""
    # 1. 尝试 SKILL.md frontmatter
    skill_md = skill_dir / "SKILL.md"
    if skill_md.exists():
        try:
            content = skill_md.read_text(encoding="utf-8")
            if content.startswith("---"):
                parts = content.split("---", 2)
                if len(parts) >= 3:
                    import yaml

                    meta = yaml.safe_load(parts[1]) or {}
                    ver = meta.get("version")
                    if ver:
                        return str(ver)
        except Exception as exc:
            logger.debug("读取 SKILL.md 版本号失败: %s", exc)

    # 2. 尝试 manifest.json
    manifest_file = skill_dir / "manifest.json"
    if manifest_file.exists():
        try:
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
            ver = data.get("version")
            if ver:
                return str(ver)
        except Exception as exc:
            logger.debug("读取 manifest 版本号失败: %s", exc)

    return "0.0.0"


def _compare_version(new_ver: str, existing_ver: str) -> int:
    """比较两个版本号。返回: 1=new更高, 0=相同, -1=existing更高。"""

    def _parse(v: str) -> tuple:
        # 去掉前缀 v, 处理 x.y.z 格式
        v = v.strip().lstrip("vV")
        parts = []
        for p in v.split("."):
            try:
                parts.append(int(p))
            except ValueError:
                parts.append(0)
        # 补齐到 3 位
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts[:3])

    try:
        new = _parse(new_ver)
        existing = _parse(existing_ver)
        if new > existing:
            return 1
        elif new < existing:
            return -1
        else:
            return 0
    except Exception:
        return 0


def _print_man_page():
    lines = [
        _c(
            "BUTLER-SKILL(1)                    User Commands                   BUTLER-SKILL(1)",
            C.BOLD,
        ),
        "",
        _c("NAME", C.BOLD),
        "     butler skill - Butler 技能管理与运行工具",
        "",
        _c("SYNOPSIS", C.BOLD),
        "     python butler_cli.py skill <command> [options] [args...]",
        "",
        _c("DESCRIPTION", C.BOLD),
        '     Butler 采用 "One Folder = One Skill" 架构。所有技能统一放在 skills/ 下，',
        "     按来源只分两类:",
        "       skills/builtin/      内置技能 (Butler 自带，含 core_plugins 核心插件)",
        "       skills/third_party/  别人写的技能 (外部安装 / 社区贡献)",
        "     技能按调用方式分为两种类型:",
        "",
        _c("     🐍 USER 技能", C.GREEN) + "  有 Python 入口 (main.py/__init__.py)，用户可直接调用",
        _c("     📖 AGENT 技能", C.BLUE) + "  纯 SKILL.md 指令集，仅供 AI 大模型使用",
        "",
        _c("COMMANDS", C.BOLD),
        _c("     list, ls", C.CYAN, C.BOLD)
        + " [-t|--type user|agent] [-l|--long] [-j|--json] [-q|--quiet]",
        "           列出所有技能 (自动区分 USER/AGENT)",
        "",
        _c("     run", C.CYAN, C.BOLD)
        + " <skill-id> [action] [--key value] [-o output] [-j|--json]",
        "           运行指定的可调用技能 (仅 USER 类型)",
        "",
        _c("     info", C.CYAN, C.BOLD) + " <skill-id> [-j|--json] [-p|--preview N]",
        "           查看技能详情 (含类型标签和 SKILL.md 预览)",
        "",
        _c("     install", C.CYAN, C.BOLD) + " -u|--url <SKILL.md URL> [-f|--force]",
        "           从远程 URL 下载并安装技能 (自动解析 frontmatter、生成 manifest)",
        "",
        _c("     install", C.CYAN, C.BOLD) + " -p|--path <本地目录> [-f|--force]",
        "           从本地目录安装技能",
        "",
        _c("     uninstall", C.CYAN, C.BOLD) + " <skill-id>",
        "           卸载 skills/ 下的技能 (插件技能请用 plugin remove)",
        "",
        _c("     roots", C.CYAN, C.BOLD) + " [-j|--json]",
        "           列出技能发现根目录及优先级 (内置 builtin / 别人写的 third_party)",
        "",
        _c("OPTIONS", C.BOLD),
        _c("     -t, --type <type>", C.CYAN) + "    过滤技能类型: user 或 agent",
        _c("     -l, --long", C.CYAN) + "          详细列表模式 (显示全部元数据)",
        _c("     -j, --json", C.CYAN) + "          以 JSON 格式输出 (适合脚本处理)",
        _c("     -q, --quiet", C.CYAN) + "        仅输出 ID (适合管道处理)",
        _c("     -o, --output <file>", C.CYAN) + "  输出到文件 (仅 run 命令)",
        _c("     -p, --preview <N>", C.CYAN) + "    SKILL.md 预览字符数 (默认 600)",
        _c("     -h, --help", C.CYAN) + "         显示帮助信息",
        _c("     -v, --verbose", C.CYAN) + "       详细输出",
        "",
        _c("EXIT CODES", C.BOLD),
        "     0   成功",
        "     1   错误 (技能未找到、执行失败)",
        "     2   用法错误 (Agent 技能不可直接运行)",
        "",
        _c("EXAMPLES", C.BOLD),
        "     # 列出所有技能",
        "     python butler_cli.py skill list",
        "",
        "     # 仅显示可调用技能",
        "     python butler_cli.py skill list -t user",
        "",
        "     # JSON 输出 (供脚本使用)",
        "     python butler_cli.py skill list -j",
        "",
        "     # 运行技能",
        "     python butler_cli.py skill run butler_expert ask --query 架构",
        "",
        "     # 查看 Agent 技能指令",
        "     python butler_cli.py skill info wps-office-expert",
        "",
        "     # 管道: 过滤技能列表",
        "     python butler_cli.py skill list -q | grep -i docx",
        "",
        "     # 保存运行结果",
        "     python butler_cli.py skill run format_convert -o result.txt",
        "",
        _c("SEE ALSO", C.BOLD),
        "     butler, butler tui, butler chat",
        "",
    ]
    print("\n".join(lines))


def _print_result_nice(result):
    if result is None:
        print(_c("✅ 技能执行完成，无返回结果。", C.GREEN))
        return

    if isinstance(result, dict):
        status = result.get("status", "")
        if status == "pending_confirmation":
            print(_c(f"⚠ 需要确认: {result.get('message', '')}", C.YELLOW))
            return
        if status == "pending_resource":
            print(_c(f"⏳ 等待资源: {result.get('message', '')}", C.YELLOW))
            return

        output = json.dumps(result, ensure_ascii=False, indent=2)
        if len(output) > 100:
            print(output)
        else:
            print(_c(str(result), C.CYAN))
    elif isinstance(result, str):
        print(result)
    else:
        print(str(result))


def _try_run_direct(
    skill_id: str,
    skill_path: Path,
    entry_file: str,
    action: str,
    extra_params: dict,
    meta: dict = None,
) -> Any | None:
    if not entry_file.endswith(".py"):
        return None

    module_name = f"skills.{skill_id}"
    try:
        spec = importlib.util.spec_from_file_location(module_name, entry_file)
        if not spec or not spec.loader:
            return None
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)

        kwargs = {"entities": extra_params or {}}

        if meta and meta.get("tools"):
            try:
                from butler.core.tool_bridge import create_skill_tools_context

                tools_ctx = create_skill_tools_context(meta)
                kwargs["tools"] = tools_ctx
            except Exception as exc:
                logger.warning("技能工具上下文创建失败，本次调用不带 tools: %s", exc)

        if hasattr(module, "handle_request"):
            return module.handle_request(action, **kwargs)

        if hasattr(module, "main") and callable(module.main):
            result = module.main(**kwargs)
            return result if result is not None else True

        if entry_file.endswith("__init__.py") or entry_file.endswith("main.py"):
            print(
                _c(f"⚠ 技能 '{skill_id}' 缺少 handle_request 或 main 函数", C.YELLOW),
                file=sys.stderr,
            )
            print(
                "   请确保入口文件定义了 handle_request(action, **kwargs) 或 main(**kwargs)。",
                file=sys.stderr,
            )
            return False

        return None
    except Exception as e:
        logger.debug(f"Direct run failed for {skill_id}: {e}")
        return None


def _try_run_skill_manager(skill_id: str, action: str, extra_params: dict) -> Any | None:
    try:
        from butler.core.skill_manager import SkillManager

        sm = SkillManager()
        sm.load_skills()
        if skill_id not in sm.manifests:
            return None
        kwargs = {"entities": extra_params or {}}
        return sm.execute(skill_id, action, **kwargs)
    except Exception as e:
        logger.debug(f"SkillManager run failed for {skill_id}: {e}")
        return None


def _try_run_isolated(
    skill_id: str, skill_path: Path, entry_file: str, action: str, extra_params: dict
) -> Any | None:
    if not entry_file.endswith(".py"):
        return None

    project_root = str(get_project_root())
    skill_env = os.environ.copy()
    skill_env["PYTHONPATH"] = f"{project_root}{os.pathsep}{skill_env.get('PYTHONPATH', '')}"

    payload = {"action": action, "kwargs": extra_params or {}}

    import subprocess

    try:
        proc = subprocess.Popen(
            [sys.executable, entry_file],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=skill_env,
            cwd=str(skill_path),
            text=True,
            bufsize=1,
        )
        proc.stdin.write(json.dumps(payload) + "\n")
        proc.stdin.flush()
        proc.stdin.close()

        stdout_lines = []
        for line in iter(proc.stdout.readline, ""):
            line = line.strip()
            if line:
                try:
                    msg = json.loads(line)
                    if isinstance(msg, dict) and "action" in msg:
                        act = msg.get("action")
                        pld = msg.get("payload", {})
                        if act == "result":
                            return pld
                        elif act == "speak":
                            print(_c(f"🔊 {pld.get('text', '')}", C.CYAN))
                        elif act == "ui_print":
                            print(_c(f"📢 {pld.get('text', '')}", C.DIM))
                        continue
                except (json.JSONDecodeError, ValueError):
                    pass  # stdout 里混有非 JSON 行（日志/提示），按普通输出跳过
                stdout_lines.append(line)

        stderr = proc.stderr.read()
        proc.wait()

        if proc.returncode != 0 and stderr:
            print(_c(f"❌ 执行失败 (exit code {proc.returncode}):", C.RED), file=sys.stderr)
            print(stderr, file=sys.stderr)
            return False

        if stdout_lines:
            print("\n".join(stdout_lines))
        else:
            print(_c(f"✅ 技能 '{skill_id}' 执行完成。", C.GREEN))
        return True

    except Exception as e:
        print(_c(f"❌ 启动子进程失败: {e}", C.RED), file=sys.stderr)
        return False


# ── Argparse setup ─────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="butler skill",
        description=_c("Butler 技能管理与运行工具 - Linux 风格命令行", C.BOLD, C.CYAN),
        add_help=False,
    )
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    # ── list ──
    p_ls = sub.add_parser("list", add_help=False, aliases=["ls"])
    p_ls.add_argument("-t", "--type", choices=["user", "agent"], default=None)
    p_ls.add_argument("-l", "--long", action="store_true")
    p_ls.add_argument("-j", "--json", action="store_true", dest="format")
    p_ls.add_argument("-q", "--quiet", action="store_true")
    p_ls.add_argument("-h", "--help", action="store_true")
    p_ls.set_defaults(func=cmd_list)

    # ── run ──
    p_run = sub.add_parser("run", add_help=False)
    p_run.add_argument("skill_id")
    p_run.add_argument("skill_action", nargs="?", default="run")
    p_run.add_argument("params", nargs=argparse.REMAINDER)
    p_run.add_argument("-o", "--output", default=None)
    p_run.add_argument("-j", "--json", action="store_true", dest="format")
    p_run.add_argument("--iso", action="store_true", help="跳过直接加载, 强制隔离运行")
    p_run.add_argument("-q", "--quiet", action="store_true")
    p_run.add_argument("-h", "--help", action="store_true")
    p_run.set_defaults(func=cmd_run)

    # ── info ──
    p_info = sub.add_parser("info", add_help=False)
    p_info.add_argument("skill_id")
    p_info.add_argument("-j", "--json", action="store_true", dest="format")
    p_info.add_argument("-p", "--preview", type=int, default=600)
    p_info.add_argument("-h", "--help", action="store_true")
    p_info.set_defaults(func=cmd_info)

    # ── uninstall ──
    p_rm = sub.add_parser("uninstall", add_help=False, aliases=["remove", "rm"])
    p_rm.add_argument("skill_id")
    p_rm.add_argument("-h", "--help", action="store_true")
    p_rm.set_defaults(func=cmd_uninstall)

    # ── roots ──
    p_roots = sub.add_parser("roots", add_help=False)
    p_roots.add_argument("-j", "--json", action="store_true", dest="format")
    p_roots.add_argument("-h", "--help", action="store_true")
    p_roots.set_defaults(func=cmd_roots)

    # ── install ──
    p_install = sub.add_parser("install", add_help=False)
    p_install.add_argument(
        "-u", "--url", default=None, help="远程 SKILL.md 的 URL，或 '-' 表示从 stdin 读取"
    )
    p_install.add_argument("-p", "--path", default=None, help="本地技能目录路径")
    p_install.add_argument("-s", "--stdin", action="store_true", help="从 stdin 读取 SKILL.md 内容")
    p_install.add_argument("-f", "--force", action="store_true", help="强制覆盖已存在的技能")
    p_install.add_argument("-h", "--help", action="store_true")
    p_install.set_defaults(func=cmd_install)

    # ── help as subcommand ──
    p_help = sub.add_parser("help", add_help=False)
    p_help.add_argument("skill_id", nargs="?", default=None)
    p_help.set_defaults(func=lambda args: _print_man_page() or 0)

    parser.set_defaults(func=None)
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.help:
        _print_man_page()
        return 0

    if not args.command:
        parser.print_help()
        print()
        _print_man_page()
        return 0

    func = getattr(args, "func", None)
    if func:
        return func(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
