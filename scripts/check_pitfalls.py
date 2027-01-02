#!/usr/bin/env python3
"""踩坑闸门：每条踩过的坑必须挂着能被自动执行/核对的守卫。

背景
----
经验记录（`experience/*.md`）只是给模型看的参考资料，没人盯就过期。
这里把「踩坑 → 避坑补丁」变成可强制的闭环：

1. 每条坑登记在 `docs/pitfalls.toml`，必须绑定一个守卫：
   - `test`：pytest 用例（最优先，能跑、能红、能防回退）；
   - `gate`：仓库内静态检查脚本（如 `scripts/check_test_quality.py`）；
   - `rule`：只能写成文字规矩的，锚定到 `AGENTS.md` 里的锚点。
2. `--check-commit-msg`：commit-msg 钩子调用，`fix(...)` 提交必须带
   `Pitfall: <id>`（引用已 guarded 的坑）或 `Pitfall: none - 原因`。
3. CI 里跑 `python3 scripts/check_pitfalls.py`：重新执行全部守卫；
   守卫测试被删、被 skip、被改到红，都会拦住。

退出码：0 通过（含警告），1 违规。
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 需要 pip install tomli
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parent.parent
REGISTRY_REL = Path("docs") / "pitfalls.toml"
GUARD_KINDS = ("test", "gate", "rule")
STATUSES = ("guarded", "open", "retired")
ID_RE = re.compile(r"^P-\d{4}-\d{3}$")
FIX_SUBJECT_RE = re.compile(r"^(fix|bugfix|hotfix)(\([^)]+\))?!?:", re.IGNORECASE)
TRAILER_RE = re.compile(r"^Pitfall:\s*(.+?)\s*$")
NONE_RE = re.compile(r"^none\s*(?:[-—:：]\s*(.+))?$", re.IGNORECASE)


def _load(repo: Path) -> tuple[list[dict[str, Any]], list[str]]:
    path = repo / REGISTRY_REL
    if not path.is_file():
        return [], [f"缺少登记表 {REGISTRY_REL}"]
    if tomllib is None:
        return [], ["解析 docs/pitfalls.toml 需要 Python 3.11+（tomllib），或先 pip install tomli"]
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        return [], [f"{REGISTRY_REL} 不是合法 TOML：{exc}"]
    entries = data.get("pitfall", [])
    if not isinstance(entries, list):
        return [], [f"{REGISTRY_REL} 的 pitfall 必须是 [[pitfall]] 数组"]
    return entries, []


def _parse_day(value: Any) -> dt.date | None:
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _run_test_guard(repo: Path, nodeid: str) -> str | None:
    """跑单个守卫测试；返回 None 表示通过，否则返回失败原因。"""
    path_part, _, rest = nodeid.partition("::")
    if not rest or not (repo / path_part).is_file():
        return f"守卫测试不存在：{nodeid}"
    if not re.search(r"(^|::)test_", nodeid):
        return f"守卫 nodeid 必须指向 test_ 开头的用例：{nodeid}"
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", nodeid],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return f"守卫测试超时（300s）：{nodeid}"
    tail = [
        line.strip() for line in (proc.stdout + "\n" + proc.stderr).splitlines() if line.strip()
    ]
    tail = [
        line.strip() for line in (proc.stdout + "\n" + proc.stderr).splitlines() if line.strip()
    ]
    summary = ""
    for line in reversed(tail):
        if re.search(r"\b(passed|failed|skipped|error|errors|deselected|no tests ran)\b", line):
            summary = line
            break
    if proc.returncode != 0:
        return f"守卫测试失败：{nodeid}（{summary or 'pytest 退出码 ' + str(proc.returncode)}）"
    if "skipped" in summary or "deselected" in summary:
        return f"守卫测试被跳过/取消选择，不能算守卫：{nodeid}（{summary}）"
    if "passed" not in summary:
        return f"守卫测试未真正执行：{nodeid}（{summary or '无摘要'}）"
    return None


def _run_gate_guard(repo: Path, guard: str) -> str | None:
    script = repo / guard
    if not script.is_file():
        return f"守卫脚本不存在：{guard}"
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return f"守卫脚本超时（300s）：{guard}"
    if proc.returncode != 0:
        detail = (proc.stdout + proc.stderr).strip().splitlines()
        last = detail[-1] if detail else f"退出码 {proc.returncode}"
        return f"守卫脚本未通过：{guard}（{last}）"
    return None


def _check_rule_guard(repo: Path, guard: str) -> str | None:
    target, sep, anchor = guard.partition("#")
    if not sep or not anchor.strip():
        return f"rule 守卫需写成 <文件>#<锚点文本>：{guard}"
    path = repo / target
    if not path.is_file():
        return f"rule 守卫指向的文件不存在：{target}"
    if anchor not in path.read_text(encoding="utf-8", errors="ignore"):
        return f"rule 锚点已丢失：{anchor}（应在 {target} 中）"
    return None


def _check_entry_shape(entry: Any) -> list[str]:
    if not isinstance(entry, dict):
        return ["pitfall 条目必须是表（[[pitfall]]）"]
    problems: list[str] = []
    pid = str(entry.get("id", "")).strip()
    label = pid or "<无 id>"
    if not ID_RE.match(pid):
        problems.append(f"[{label}] id 格式应为 P-YYYY-NNN")
    if not str(entry.get("title", "")).strip():
        problems.append(f"[{label}] 缺少 title")
    if entry.get("guard_kind") not in GUARD_KINDS:
        problems.append(f"[{label}] guard_kind 只能是 {'/'.join(GUARD_KINDS)}")
    if entry.get("status") not in STATUSES:
        problems.append(f"[{label}] status 只能是 {'/'.join(STATUSES)}")
    if not str(entry.get("guard", "")).strip() and entry.get("status") != "open":
        problems.append(f"[{label}] status={entry.get('status')} 时必须填写 guard")
    if entry.get("status") != "open" and _parse_day(entry.get("recorded_at")) is None:
        problems.append(f"[{label}] recorded_at 需为 YYYY-MM-DD")
    return problems


def check(
    repo: Path,
    *,
    run_guards: bool = True,
    stale_days: int = 14,
    today: dt.date | None = None,
) -> tuple[list[str], list[str]]:
    """返回 (违规列表, 警告列表)。违规会让闸门失败，警告只提示。"""
    entries, problems = _load(repo)
    warnings: list[str] = []
    if problems:
        return problems, warnings
    today = today or dt.date.today()
    seen: set[str] = set()
    for entry in entries:
        shape = _check_entry_shape(entry)
        problems.extend(shape)
        if shape:
            continue
        pid = str(entry["id"]).strip()
        if pid in seen:
            problems.append(f"[{pid}] id 重复")
            continue
        seen.add(pid)
        status = entry["status"]
        kind = entry["guard_kind"]
        guard = str(entry.get("guard", "")).strip()
        if status == "retired":
            continue
        if status == "open":
            recorded = _parse_day(entry.get("recorded_at"))
            if recorded is not None and (today - recorded).days > stale_days:
                warnings.append(
                    f"[{pid}] 登记已 {(today - recorded).days} 天仍是 open，请补守卫（test/gate/rule）或退役"
                )
            continue
        # status == "guarded"
        if kind == "rule":
            err = _check_rule_guard(repo, guard)
            if err:
                problems.append(f"[{pid}] {err}")
        elif run_guards:
            err = _run_test_guard(repo, guard) if kind == "test" else _run_gate_guard(repo, guard)
            if err:
                problems.append(f"[{pid}] {err}")
        else:
            # 只做结构校验（单元测试里用，避免嵌套起 pytest）
            head = guard.split("::", 1)[0] if kind == "test" else guard.split("#", 1)[0]
            if not (repo / head).exists():
                problems.append(f"[{pid}] 守卫目标不存在：{guard}")
    return problems, warnings


def check_commit_message(message: str, repo: Path) -> list[str]:
    """commit-msg 钩子的校验逻辑：fix 类提交必须带 Pitfall trailer。"""
    lines = [line.rstrip() for line in message.strip().splitlines()]
    if not lines:
        return ["空提交信息"]
    subject = lines[0].strip()
    if re.match(r"^(merge|revert)\b", subject, re.IGNORECASE):
        return []
    if not FIX_SUBJECT_RE.match(subject):
        return []
    trailer = None
    for line in lines[1:]:
        match = TRAILER_RE.match(line.strip())
        if match:
            trailer = match.group(1)
    if trailer is None:
        return [
            "fix 类型提交缺少踩坑引用：请在提交信息末尾加一行\n"
            "  Pitfall: P-YYYY-NNN        # 本次修的坑（须已在 docs/pitfalls.toml 登记且守卫通过）\n"
            "  Pitfall: none - 原因       # 确认不是长期会复发的缺陷时"
        ]
    none_match = NONE_RE.match(trailer.strip())
    if none_match:
        if not (none_match.group(1) or "").strip():
            return ["Pitfall: none 后面必须写原因（Pitfall: none - 例如：仅文案调整）"]
        return []
    pid = trailer.strip().split()[0]
    entries, load_problems = _load(repo)
    if load_problems:
        return load_problems
    entry = next(
        (item for item in entries if isinstance(item, dict) and item.get("id") == pid), None
    )
    if entry is None:
        return [f"Pitfall: {pid} 未在 {REGISTRY_REL} 登记，请先登记并绑定守卫"]
    status = entry.get("status")
    if status == "open":
        return [
            f"Pitfall: {pid} 仍是 open：还没补守卫（test/gate/rule）。补完再提交，或在提交信息里引用别的已守卫条目"
        ]
    if status == "retired":
        return [f"Pitfall: {pid} 已退役。这个坑又出现了：请把该条改回 guarded 并补强守卫"]
    if status != "guarded":
        return [f"Pitfall: {pid} 状态异常：{status}"]
    return []


def _read_message(source: str) -> str:
    if source == "-":
        return sys.stdin.read()
    return Path(source).read_text(encoding="utf-8", errors="ignore")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Butler 踩坑闸门：每条坑必须有可执行的守卫")
    parser.add_argument("--repo", default=".", help="仓库根目录，默认当前目录")
    parser.add_argument(
        "--check-commit-msg", metavar="FILE", help="校验提交信息文件（- 表示标准输入）"
    )
    parser.add_argument(
        "--no-run-tests", action="store_true", help="只做结构与引用检查，不真正跑守卫测试"
    )
    parser.add_argument(
        "--stale-days", type=int, default=14, help="open 超过多少天给出警告，默认 14"
    )
    parser.add_argument("--list", action="store_true", help="列出全部踩坑条目")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    if args.check_commit_msg:
        problems = check_commit_message(_read_message(args.check_commit_msg), repo)
        for problem in problems:
            print(f"[pitfall] {problem}", file=sys.stderr)
        return 1 if problems else 0

    if args.list:
        entries, load_problems = _load(repo)
        for problem in load_problems:
            print(f"[error] {problem}", file=sys.stderr)
        if load_problems:
            return 1
        for entry in entries:
            print(
                f"{entry.get('id', '?'):<12} {entry.get('status', '?'):<8} "
                f"{entry.get('guard_kind', '?'):<5} {entry.get('guard', '') or '-'}  {entry.get('title', '')}"
            )
        return 0

    problems, warnings = check(repo, run_guards=not args.no_run_tests, stale_days=args.stale_days)
    for warning in warnings:
        print(f"[warn] {warning}")
    for problem in problems:
        print(f"[fail] {problem}", file=sys.stderr)
    if problems:
        print(f"踩坑闸门未通过：{len(problems)} 个问题（{REGISTRY_REL}）", file=sys.stderr)
        return 1
    entries, _ = _load(repo)
    guarded = sum(1 for e in entries if isinstance(e, dict) and e.get("status") == "guarded")
    opened = sum(1 for e in entries if isinstance(e, dict) and e.get("status") == "open")
    print(f"踩坑闸门通过：{guarded} 条已守卫，{opened} 条待补守卫，{len(warnings)} 条警告。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
