#!/usr/bin/env python3
"""scripts/check_pass_except.py

第 12 轮（异常可观测）静态护栏：禁止静默异常（pass-only except）。

规则：
1. `except ...: pass`（处理器体只有 pass）会隐藏初始化失败、配置解析失败、
   插件加载失败与清理失败，必须补充日志（exc_info=True）或明确降级返回值。
2. 禁止吞掉 KeyboardInterrupt / SystemExit：处理器若位于循环体内，必须显式
   中断/退出（raise / return / break / continue / sys.exit），否则 Ctrl+C 会失效。
   顶层 CLI 入口的“打印告别语后自然返回”属于优雅退出，不在此列。
3. 极少数确需静默的位置必须登记到 PASS_EXCEPT_ALLOWLIST 并注明原因（只减不增）。

用法：
    python3 scripts/check_pass_except.py           # 人类可读报告
    python3 scripts/check_pass_except.py --json    # 机器可读

对应整改方案：docs/REMAINING_PLAN.md -> P1-2。
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = ("butler", "package")

# 静默异常白名单："相对路径:行号" -> 原因。只减不增；新增必须写清为什么可以静默。
PASS_EXCEPT_ALLOWLIST: dict[str, str] = {}

FORBIDDEN_TYPES = ("KeyboardInterrupt", "SystemExit")

# 中断/退出类处理器允许的“显式终止”语句/调用
_TERMINATION_CALLS = {("sys", "exit"), ("os", "_exit"), ("exit",), ("quit",), ("builtins", "exit")}


def _has_termination(handler: ast.ExceptHandler) -> bool:
    """处理器体是否显式改变控制流：raise / return / break / continue / exit()。"""
    for st in handler.body:
        for sub in ast.walk(st):
            if isinstance(sub, (ast.Raise, ast.Return, ast.Break, ast.Continue)):
                return True
            if isinstance(sub, ast.Call):
                fn = sub.func
                if isinstance(fn, ast.Name) and fn.id in ("exit", "quit"):
                    return True
                if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
                    if (fn.value.id, fn.attr) in _TERMINATION_CALLS:
                        return True
    return False


def _handler_scope_stack(tree: ast.AST) -> dict[int, bool]:
    """返回 ExceptHandler.lineno -> 该处理器是否位于循环体内（同一函数/模块作用域）。"""
    result: dict[int, bool] = {}

    def visit(node: ast.AST, in_loop: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ExceptHandler):
                result[child.lineno] = in_loop
                visit(child, in_loop)
            elif isinstance(child, (ast.For, ast.AsyncFor, ast.While)):
                visit(child, True)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                # 新的作用域：循环链不跨函数边界
                visit(child, False)
            else:
                visit(child, in_loop)

    visit(tree, False)
    return result


def scan() -> dict:
    violations: list[dict] = []
    forbidden: list[dict] = []
    scanned = 0

    for base in SCAN_DIRS:
        root = ROOT / base
        if not root.exists():
            continue
        for py in sorted(root.rglob("*.py")):
            if any(p in py.parts for p in ("build", "venv", ".venv", "__pycache__")):
                continue
            scanned += 1
            rel = py.relative_to(ROOT).as_posix()
            try:
                tree = ast.parse(py.read_text(encoding="utf-8", errors="ignore"))
            except SyntaxError:
                violations.append({"at": f"{rel}:0", "kind": "syntax-error"})
                continue

            scope_flags = _handler_scope_stack(tree)
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                body = node.body
                loc = f"{rel}:{node.lineno}"

                # 1. pass-only 处理器
                if body and all(isinstance(st, ast.Pass) for st in body):
                    if loc in PASS_EXCEPT_ALLOWLIST and PASS_EXCEPT_ALLOWLIST[loc].strip():
                        continue
                    violations.append({"at": loc, "kind": "pass-only-except"})
                    continue

                # 2. 循环体内吞掉 KeyboardInterrupt / SystemExit（中断失效）
                names: list[str] = []
                if isinstance(node.type, ast.Name):
                    names = [node.type.id]
                elif isinstance(node.type, ast.Tuple):
                    names = [e.id for e in node.type.elts if isinstance(e, ast.Name)]
                if any(n in FORBIDDEN_TYPES for n in names) and scope_flags.get(node.lineno, False):
                    if not _has_termination(node):
                        forbidden.append({"at": loc, "kind": "swallowed-" + "-".join(names)})

    stale = [k for k in PASS_EXCEPT_ALLOWLIST if k not in {v["at"] for v in violations}]
    return {
        "ok": not violations and not forbidden,
        "scanned_files": scanned,
        "violations": violations,
        "forbidden": forbidden,
        "stale_allowlist": stale,
    }


def main(argv: list[str]) -> int:
    result = scan()
    if "--json" in argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"静默异常扫描（{', '.join(SCAN_DIRS)}/，共 {result['scanned_files']} 个文件）")
        if result["violations"]:
            print(f"\n[FAIL] pass-only except 共 {len(result['violations'])} 处：")
            for v in result["violations"][:40]:
                print(f"  - {v['at']}")
            if len(result["violations"]) > 40:
                print(f"  ... 其余 {len(result['violations']) - 40} 处省略")
        if result["forbidden"]:
            print(f"\n[FAIL] 吞掉 KeyboardInterrupt/SystemExit 共 {len(result['forbidden'])} 处：")
            for v in result["forbidden"]:
                print(f"  - {v['at']}")
        if result["stale_allowlist"]:
            print(f"\n[warn] 白名单中已不存在的条目（请清理）: {result['stale_allowlist']}")
        if result["ok"]:
            print("\n[OK] 无静默异常，无被吞掉的中断异常")
        else:
            print(
                "\n修复方式二选一：改为具体异常类型；或保留宽异常时补充 "
                'logger.debug/warning(..., exc_info=True) / 明确降级返回值。'
            )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
