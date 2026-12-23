"""``butler app``：软件盘点、卸载计划、隔离区。

刻意做成「先看计划，再确认删除」两步，CLI 里不会有一句命令直接把目录清空。
"""

from __future__ import annotations

import json
import sys

from .core.utils import format_bytes
from .main import handle_request


def _print_plan(plan: dict) -> None:
    print(f"\n{plan['name']}  {plan.get('version') or ''}  ({plan.get('source') or '未知来源'})")
    if plan.get("install_location"):
        print(f"安装位置：{plan['install_location']}")
    uninstaller = plan.get("uninstaller") or {}
    if uninstaller.get("command"):
        print(f"官方卸载：{uninstaller['command']}")
    else:
        print("官方卸载：没有（只能清残留）")

    files = plan.get("files") or []
    if files:
        print(f"\n可清理的文件（{len(files)} 项）")
        for index, item in enumerate(files, start=1):
            mark = "✓" if item["safe"] else "×"
            print(f"  [{index}] {mark} {item['path']}  {item['size_text']}")
            if not item["safe"]:
                print(f"        拒绝原因：{item['reason']}")
    reg = [item for item in plan.get("registry") or [] if item["allowed"]]
    if reg:
        print(f"\n可删除的注册表项（{len(reg)} 项，删除前自动导出 .reg）")
        for index, item in enumerate(reg, start=1):
            print(f"  [r{index}] {item['full']}")
    for note in plan.get("notes") or []:
        print(f"! {note}")
    if plan.get("needs_elevation"):
        print("! 需要管理员权限：请在提权终端里运行")
    print()


def _suggest(name: str, limit: int = 5) -> list[str]:
    """找不到精确名字时给几个候选。宽松包含只用于提示，不用于决定删什么。"""
    from .core.matching import normalize

    target = normalize(name)
    if len(target) < 2:
        return []
    data = handle_request("list_software")
    hits = []
    for item in data.get("items") or []:
        candidate = normalize(item["name"])
        if candidate.startswith(target) or target in candidate:
            hits.append(item["name"])
    return hits[:limit]


def _report_lookup_failure(data: dict, name: str) -> int:
    print(data.get("message") or "生成计划失败")
    hints = _suggest(name)
    if hints:
        print("你是不是想找：" + "、".join(hints))
        print(f'换名字再试，例如：butler app plan "{hints[0]}"')
    return 1


def cmd_list(args) -> int:
    data = handle_request("list_software")
    items = data.get("items") or []
    query = (getattr(args, "search", "") or "").lower()
    if query:
        items = [item for item in items if query in item["name"].lower()]
    if getattr(args, "json", False):
        print(json.dumps({"count": len(items), "items": items}, ensure_ascii=False, indent=2))
        return 0
    if not items:
        print("没有找到已安装的软件")
        return 0
    print(f"{len(items)} 个已安装软件")
    for item in items:
        size = item.get("size_text") or "-"
        print(f"  {item['name'][:38]:<40} {item.get('version', '')[:12]:<14} {size:>9}")
    return 0


def cmd_plan(args) -> int:
    data = handle_request("plan", name=args.name)
    if data.get("status") != "ok":
        return _report_lookup_failure(data, args.name)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    _print_plan(data)
    return 0


def cmd_remove(args) -> int:
    plan = handle_request("plan", name=args.name)
    if plan.get("status") != "ok":
        return _report_lookup_failure(plan, args.name)
    _print_plan(plan)

    files = [item["path"] for item in plan.get("files") or [] if item["safe"]]
    reg = [item["full"] for item in plan.get("registry") or [] if item["allowed"]]
    if not files and not reg:
        print("没有可清理的东西")
        return 0

    if not getattr(args, "yes", False):
        answer = (
            input(
                f"将把 {len(files)} 个目录/文件和 {len(reg)} 个注册表项移入隔离区（可还原）。确认？[y/N] "
            )
            .strip()
            .lower()
        )
        if answer not in {"y", "yes"}:
            print("已取消，什么都没做")
            return 1

    if getattr(args, "dry_run", False):
        result = handle_request("apply", name=args.name, files=files, registry=reg, dry_run=True)
        print(result.get("message"))
        return 0

    result = handle_request(
        "apply",
        name=args.name,
        files=files,
        registry=reg,
        run_uninstaller=bool(getattr(args, "run_uninstaller", False)),
        dry_run=False,
    )
    print(result.get("message"))
    if result.get("rejected"):
        for item in result["rejected"]:
            print(f"  跳过 {item['path']}：{item['reason']}")
    if result.get("registry"):
        for item in result["registry"]:
            state = "已导出并删除" if item.get("deleted") else "未删除"
            print(f"  注册表 {item['key']}：{state}")
    if result.get("quarantine_id"):
        print(f"  还原：butler app restore {result['quarantine_id']}")
    return 0 if result.get("status") == "ok" else 1


def cmd_quarantine(args) -> int:
    data = handle_request("quarantine_list", limit=30)
    items = data.get("items") or []
    if not items:
        print("隔离区是空的")
        return 0
    print(f"隔离区里 {len(items)} 个批次")
    for item in items:
        size = format_bytes(item.get("size") or 0)
        print(f"  {item['id']}  {item['created_text']}  {size:>9}  {item['reason']}")
    return 0


def cmd_restore(args) -> int:
    data = handle_request("quarantine_restore", id=args.id)
    if data.get("status") != "ok":
        print(data.get("message", "还原失败"))
        return 1
    print(f"已还原 {data.get('count', 0)} 项")
    for item in data.get("skipped") or []:
        print(f"  跳过 {item['origin']}：{item['reason']}")
    return 0


def cmd_purge(args) -> int:
    if not getattr(args, "yes", False):
        answer = input("彻底删除后无法恢复，确认？[y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("已取消")
            return 1
    data = handle_request("quarantine_purge", id=args.id)
    print("已彻底删除" if data.get("status") == "ok" else data.get("message", "删除失败"))
    return 0 if data.get("status") == "ok" else 1


def cmd_paths(args) -> int:
    """打印当前允许删除的白名单根，便于排查「为什么它说不能删」。"""
    from .core import guard

    roots = guard.platform_roots()
    print("允许删除的白名单根：")
    for root in roots:
        print(f"  {root}")
    if not roots:
        print("  （无：当前平台没有识别到可删目录）")
    if args.path:
        verdict = guard.check(args.path, roots)
        print(f"\n{verdict.path}\n  {'可以删除' if verdict.ok else '不允许'}：{verdict.reason}")
    return 0


def build_parser():
    import argparse

    parser = argparse.ArgumentParser(prog="butler app", description="软件盘点与深度卸载")
    sub = parser.add_subparsers(dest="app_command")

    list_parser = sub.add_parser("list", help="列出已安装软件")
    list_parser.add_argument("--search", default="", help="按名字过滤")
    list_parser.add_argument("--json", action="store_true", help="输出 JSON")

    plan_parser = sub.add_parser("plan", help="看卸载计划（不删任何东西）")
    plan_parser.add_argument("name")
    plan_parser.add_argument("--json", action="store_true")

    remove_parser = sub.add_parser("remove", help="按计划把残留移入隔离区")
    remove_parser.add_argument("name")
    remove_parser.add_argument("--yes", action="store_true", help="跳过确认（脚本用）")
    remove_parser.add_argument("--dry-run", action="store_true", help="只预演")
    remove_parser.add_argument(
        "--run-uninstaller", action="store_true", help="先调用官方卸载程序再清残留"
    )

    sub.add_parser("quarantine", help="列出隔离区")

    restore_parser = sub.add_parser("restore", help="从隔离区还原一个批次")
    restore_parser.add_argument("id")

    purge_parser = sub.add_parser("purge", help="彻底删除一个批次")
    purge_parser.add_argument("id")
    purge_parser.add_argument("--yes", action="store_true")

    paths_parser = sub.add_parser("paths", help="看允许删除的白名单根")
    paths_parser.add_argument("path", nargs="?", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = getattr(args, "app_command", None)
    handlers = {
        "list": cmd_list,
        "plan": cmd_plan,
        "remove": cmd_remove,
        "quarantine": cmd_quarantine,
        "restore": cmd_restore,
        "purge": cmd_purge,
        "paths": cmd_paths,
    }
    if command not in handlers:
        parser.print_help()
        return 0
    try:
        return handlers[command](args)
    except KeyboardInterrupt:
        print("\n已中断")
        return 130


if __name__ == "__main__":
    sys.exit(main())
