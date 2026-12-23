"""``butler upgrade``：先看版本、再校验清单、最后才落地。

butler upgrade status                  # 当前版本、上次状态、有哪些备份
butler upgrade check                   # 问 GitHub 有没有新版本（只读）
butler upgrade apply --from-zip pkg.zip --manifest manifest.json
butler upgrade apply --from-zip pkg.zip --manifest manifest.json --dry-run
butler upgrade rollback [--id <backup>]
butler upgrade backups                 # 列出可回滚的备份
"""

from __future__ import annotations

import sys
from pathlib import Path

from butler.core.self_upgrade import (
    BackupStore,
    Manifest,
    SelfUpgrade,
    UpgradeError,
    current_version,
)


def _print_status(upgrade: SelfUpgrade) -> None:
    status = upgrade.status()
    print(f"当前版本：{status['version']}")
    phase = status.get("phase") or "无进行中的升级"
    print(f"上次状态：{phase}")
    if status.get("backup_id"):
        print(f"最近备份：{status['backup_id']}")
    backups = status.get("backups") or []
    print(f"可回滚备份：{len(backups)} 份" + (f"（最新 {backups[0]}）" if backups else ""))
    lock = status.get("lock") or {}
    if lock:
        print(f"⚠ 升级锁存在：pid {lock.get('pid')}，{lock.get('version')}")
    print(f"状态文件：{status['state_path']}")
    print(f"日志目录：{status['log_dir']}")


def _print_check(result) -> None:
    print(result.message)
    if result.changelog:
        print("\n更新内容：")
        for line in result.changelog.strip().splitlines()[:40]:
            print(f"  {line}")


def run_upgrade(args) -> int:
    upgrade = SelfUpgrade()
    sub = getattr(args, "sub", "status") or "status"

    # 每次进来先看有没有半截的升级，避免在坏版本上继续操作
    recovered = upgrade.recover()
    if recovered.get("status") == "recovered":
        print(
            f"⚠ 发现上次升级没走完（{recovered.get('phase')}），已自动还原到 {recovered.get('backup_id')}"
        )

    if sub == "status":
        _print_status(upgrade)
        return 0

    if sub == "check":
        result = upgrade.check()
        _print_check(result)
        return 0 if result.status in {"up_to_date", "update_available"} else 1

    if sub == "backups":
        store = BackupStore(upgrade.work_dir / "backups")
        archives = store.archives()
        if not archives:
            print("还没有备份")
            return 0
        print(f"{len(archives)} 份备份（只保留最近 {store.keep} 份）")
        for archive in archives:
            size = archive.stat().st_size / 1024
            print(f"  {archive.stem}  {size:8.1f} KB")
        return 0

    if sub == "rollback":
        result = upgrade.rollback(getattr(args, "id", None))
        print(result.message)
        return 0 if result.status == "ok" else 1

    if sub == "apply":
        zip_path = getattr(args, "from_zip", None)
        manifest_path = getattr(args, "manifest", None)
        if not zip_path:
            # 没有本地包就先查一下有没有新版本，把「怎么升」讲清楚
            check = upgrade.check()
            _print_check(check)
            if check.status == "update_available":
                print("\n下载发布包和 manifest.json 后运行：")
                print("  butler upgrade apply --from-zip <发布包.zip> --manifest manifest.json")
            return 0 if check.status in {"up_to_date", "update_available"} else 1
        if not manifest_path:
            guess = Path(zip_path).with_name("manifest.json")
            if not guess.is_file():
                print("缺少清单：请同时提供 --manifest manifest.json（清单里是逐文件 SHA-256）")
                return 1
            manifest_path = str(guess)
        try:
            manifest = Manifest.load(Path(manifest_path))
        except UpgradeError as exc:
            print(f"清单有问题：{exc}")
            return 1

        print(f"当前版本 {current_version()} → 目标版本 {manifest.version}")
        print(f"将写入 {len(manifest.files)} 个文件，删除 {len(manifest.delete)} 个旧文件")
        if manifest.changelog:
            print("\n更新内容：")
            for line in manifest.changelog.strip().splitlines()[:20]:
                print(f"  {line}")
        if not getattr(args, "yes", False) and not getattr(args, "dry_run", False):
            answer = input("确认升级？（会先备份，失败自动回滚）[y/N] ").strip().lower()
            if answer not in {"y", "yes"}:
                print("已取消，什么都没改")
                return 1

        result = upgrade.apply(
            Path(zip_path),
            manifest=manifest,
            allow_downgrade=bool(getattr(args, "allow_downgrade", False)),
            dry_run=bool(getattr(args, "dry_run", False)),
            manifest_path=Path(manifest_path),
        )
        print(result.message)
        if result.log_path:
            print(f"日志：{result.log_path}")
        if result.status == "ok":
            print("重启 butler 让新版本生效：butler restart（或先 butler doctor 复查）")
        return 0 if result.status in {"ok", "dry_run"} else 1

    print(f"不认识的子命令：{sub}", file=sys.stderr)
    return 2
