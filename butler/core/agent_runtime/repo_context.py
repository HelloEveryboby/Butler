"""仓库上下文预热包（repo context pack）。

动机：Agent 每次开工都从零 ``ls`` / ``grep`` 重新认识项目，"这个仓库长什么样"
这部分思考每轮都要花一遍 token。做法是把它预计算成一份小 Markdown：结构、入口、
关键命令、测试位置，然后在 system prompt 里注入。

命中与失效：包里存 ``git HEAD + .git/index mtime`` 的指纹。pull / merge / commit
都会改 index mtime，因此下次启动自动重建；其余时间只读一份缓存文件，毫秒级。

钩子：``scripts/install_git_hooks.py`` 会装 ``post-merge`` / ``post-checkout``，
每次代码落到工作区就重建一次，等价于"上传即生效，Agent 不必从头想"。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

PACK_DIRNAME = ".butler"
PACK_FILENAME = "context_pack.md"
META_FILENAME = "context_pack.json"

# 注入 system prompt 的默认上限：约 1.5k token，宁短勿长。
DEFAULT_PROMPT_CHARS = 3500
# 生成时允许的上限，写盘不受 prompt 预算限制。
MAX_BUILD_CHARS = 20000

SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "target",
    ".butler",
    "data",
    "logs",
    ".idea",
    ".vscode",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "htmlcov",
    ".eggs",
}

ENTRY_CANDIDATES = (
    "main.py",
    "app.py",
    "run.py",
    "server.py",
    "manage.py",
    "butler/main.py",
    "butler/__main__.py",
    "src/main.py",
)

DOC_CANDIDATES = ("README.md", "README.rst", "docs/README.md", "AGENTS.md")


def _git(root: Path, *args: str, timeout: float = 5.0) -> str:
    """跑一条 git 命令，失败返回空串（无 git 环境时整套逻辑要能降级）。"""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if out.returncode != 0:
        return ""
    return out.stdout.strip()


def fingerprint(root: Path) -> str:
    """HEAD + index mtime 的短指纹；任何一次落盘都会让它变。"""
    head = _git(root, "rev-parse", "HEAD") or "no-git"
    index = root / ".git" / "index"
    try:
        tick = str(index.stat().st_mtime_ns)
    except OSError:
        tick = "no-index"
    return hashlib.sha256(f"{head}|{tick}".encode()).hexdigest()[:16]


def _tracked_files(root: Path, limit: int = 6000) -> list[str]:
    """优先用 git ls-files（快且不含忽略项），否则退回有限深度遍历。"""
    listed = _git(root, "ls-files")
    if listed:
        files = [line for line in listed.splitlines() if line.strip()]
        return files[:limit]
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        depth = Path(dirpath).relative_to(root).parts
        if len(depth) > 4:
            dirnames[:] = []
            continue
        for name in filenames:
            files.append(str((Path(dirpath) / name).relative_to(root)))
            if len(files) >= limit:
                return files
    return files


def _tree_section(files: list[str], max_dirs: int = 18) -> str:
    """按一级目录聚合文件数，只给规模，不逐文件罗列。"""
    buckets: dict[str, int] = {}
    for rel in files:
        top = rel.split("/", 1)[0] if "/" in rel else "(根目录)"
        buckets[top] = buckets.get(top, 0) + 1
    ordered = sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0]))[:max_dirs]
    if not ordered:
        return ""
    lines = [
        f"- {name}/：{count} 个文件" if name != "(根目录)" else f"- 根目录：{count} 个文件"
        for name, count in ordered
    ]
    return "\n".join(lines)


def _entry_section(root: Path, files: list[str]) -> str:
    hits = [p for p in ENTRY_CANDIDATES if (root / p).exists()]
    scripts = [f for f in files if f.startswith("scripts/") and f.endswith(".py")][:6]
    parts = []
    if hits:
        parts.append("入口：" + "、".join(f"`{h}`" for h in hits))
    if scripts:
        parts.append("脚本：" + "、".join(f"`{s}`" for s in scripts))
    return "\n".join(parts)


def _command_section(root: Path) -> str:
    """从 Makefile / pyproject 里捞可执行命令，省掉 Agent 自己翻配置。"""
    commands: list[str] = []
    makefile = root / "Makefile"
    if makefile.exists():
        try:
            for line in makefile.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line and not line.startswith((" ", "\t", "#")) and ":" in line:
                    target = line.split(":", 1)[0].strip()
                    if target and not target.startswith("."):
                        commands.append(f"make {target}")
        except OSError as exc:
            logger.debug("读取 Makefile 失败，跳过构建命令: %s", exc)
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        try:
            text = pyproject.read_text(encoding="utf-8", errors="ignore")
            for line in text.splitlines():
                low = line.strip().lower()
                if low.startswith(("pytest", "ruff", "black", "mypy")) and "=" in low:
                    commands.append(line.strip())
        except OSError as exc:
            logger.debug("读取 pyproject.toml 失败，跳过构建命令: %s", exc)
    deduped = list(dict.fromkeys(commands))[:14]
    return "\n".join(f"- `{c}`" for c in deduped)


def _doc_section(root: Path) -> str:
    for rel in DOC_CANDIDATES:
        path = root / rel
        if not path.exists():
            continue
        try:
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if stripped.startswith("#"):
                    return stripped.lstrip("# ").strip()[:160]
        except OSError:
            continue
    return ""


def build(root: Path, max_chars: int = MAX_BUILD_CHARS) -> str:
    """生成仓库预热包正文。"""
    files = _tracked_files(root)
    head = _git(root, "rev-parse", "--short", "HEAD") or "no-git"
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD") or "-"
    title = _doc_section(root) or root.name

    blocks = [
        f"# 仓库上下文：{root.name}",
        f"分支 `{branch}` @ `{head}`，跟踪 {len(files)} 个文件。{('简介：' + title) if title else ''}".strip(),
    ]
    tree = _tree_section(files)
    if tree:
        blocks.append("## 目录规模\n" + tree)
    entry = _entry_section(root, files)
    if entry:
        blocks.append("## 入口与脚本\n" + entry)
    commands = _command_section(root)
    if commands:
        blocks.append("## 常用命令\n" + commands)
    tests = [f for f in files if f.startswith("tests/")]
    if tests:
        blocks.append(f"## 测试\n- tests/ 下 {len(tests)} 个文件，跑 `pytest tests` 即可")

    text = "\n\n".join(blocks)
    if len(text) > max_chars:
        text = text[: max_chars - 40].rstrip() + "\n\n…（已截断）"
    return text


@dataclass
class PackState:
    path: Path
    built: bool
    fingerprint: str
    chars: int


def _pack_paths(root: Path) -> tuple[Path, Path]:
    base = root / PACK_DIRNAME
    return base / PACK_FILENAME, base / META_FILENAME


def load(
    root: Path, max_chars: int = DEFAULT_PROMPT_CHARS, force: bool = False
) -> tuple[str, PackState]:
    """读取预热包；指纹不匹配或强制时重建。"""
    pack_path, meta_path = _pack_paths(root)
    current = fingerprint(root)
    if not force and pack_path.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
        if meta.get("fingerprint") == current:
            try:
                text = pack_path.read_text(encoding="utf-8")
            except OSError:
                text = ""
            if text:
                return text[:max_chars], PackState(pack_path, False, current, len(text))

    text = build(root)
    try:
        pack_path.parent.mkdir(parents=True, exist_ok=True)
        pack_path.write_text(text, encoding="utf-8")
        meta_path.write_text(
            json.dumps(
                {"fingerprint": current, "built_at": int(time.time()), "chars": len(text)},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.debug("写入仓库上下文缓存元数据失败: %s", exc)
    return text[:max_chars], PackState(pack_path, True, current, len(text))


def _project_root() -> Path:
    try:
        from butler.core.constants import PROJECT_ROOT

        return Path(PROJECT_ROOT)
    except Exception:
        return Path.cwd()


def repo_context_block(
    root: Path | str | None = None, max_chars: int = DEFAULT_PROMPT_CHARS
) -> str:
    """给 system prompt 用的片段；任何异常都降级为空串，绝不阻断主循环。"""
    try:
        target = Path(root) if root else _project_root()
        if not target.exists():
            return ""
        text, _ = load(target, max_chars=max_chars)
        if not text.strip():
            return ""
        return (
            "当前工作仓库（自动预热，无需重新探索）：\n\n"
            + text
            + "\n\n需要细节时再用 grep/read 精确查看，不要整体重读文件。"
        )
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Butler 仓库上下文预热包")
    parser.add_argument("--root", default=None, help="仓库根目录，默认当前项目")
    parser.add_argument("--rebuild", action="store_true", help="强制重建")
    parser.add_argument("--show", action="store_true", help="打印内容")
    args = parser.parse_args(argv)

    root = Path(args.root) if args.root else _project_root()
    text, state = load(root, max_chars=MAX_BUILD_CHARS, force=args.rebuild)
    print(
        f"[repo-context] {state.path} {'rebuilt' if state.built else 'cache-hit'} "
        f"fingerprint={state.fingerprint} chars={state.chars}"
    )
    if args.show:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
