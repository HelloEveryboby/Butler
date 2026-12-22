#!/usr/bin/env python3
"""导出 Web 契约 —— Python 唯一的字段声明 → 前端 TS 类型的来源。

产出 ``web/contract.json``，包含：

    routes      FastAPI 的路由表（方法、路径、operationId）
    schedule    定时任务的枚举值、任务/运行视图字段及其 TS 类型

用法：

    python3 scripts/export_web_contract.py
    python3 scripts/export_web_contract.py --check   # 只在过期时返回 1

改完 ``butler/core/schedule_api.py`` 的字段表后重新跑一次，再跑
``cd web && pnpm gen`` 生成 TS 类型。测试 ``tests/unit/test_web_contract.py``
会在契约文件过期时失败，避免"Python 改了、前端没跟上"。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACT_PATH = ROOT / "web" / "contract.json"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def build_contract() -> dict:
    from butler.core.api import app
    from butler.core.schedule_api import (
        RUN_VIEW_FIELDS,
        SCHEDULE_ACTIONS,
        TASK_VIEW_FIELDS,
    )

    openapi = app.openapi()
    routes = []
    for path, operations in openapi.get("paths", {}).items():
        for method, spec in operations.items():
            if method.lower() not in ("get", "post", "put", "delete", "patch"):
                continue
            routes.append(
                {
                    "method": method.upper(),
                    "path": path,
                    "operationId": spec.get("operationId", ""),
                    "summary": (spec.get("summary") or "").strip(),
                }
            )
    routes.sort(key=lambda item: (item["path"], item["method"]))

    return {
        "version": 1,
        "source": "butler/core/schedule_api.py",
        "routes": routes,
        "schedule": {
            "base_path": "/api/features/schedule",
            "actions": list(SCHEDULE_ACTIONS),
            "kinds": [
                {"value": "once", "label": "一次", "needs": ["at"]},
                {"value": "every_minutes", "label": "每 N 分钟", "needs": ["minutes"]},
                {"value": "every_hours", "label": "每 N 小时", "needs": ["hours"]},
                {"value": "daily", "label": "每天", "needs": ["at"]},
                {"value": "weekdays", "label": "工作日", "needs": ["at"]},
                {"value": "weekly", "label": "每周", "needs": ["weekdays", "at"]},
                {"value": "monthly", "label": "每月", "needs": ["day", "at"]},
                {"value": "cron", "label": "自定义 Cron", "needs": ["expr"]},
            ],
            "modes": [
                {"value": "continue", "label": "继续已有会话", "needs": ["session_id"]},
                {"value": "new", "label": "每次开启新会话", "needs": []},
                {"value": "standalone", "label": "独立任务（沿用现有设置）", "needs": []},
            ],
            "policies": [
                {"value": "important", "label": "重要更新"},
                {"value": "every", "label": "每次运行结束"},
                {"value": "failures", "label": "仅失败时"},
                {"value": "off", "label": "关闭"},
            ],
            "channels": [
                {"value": "desktop", "label": "桌面系统通知"},
                {"value": "im", "label": "IM 渠道"},
            ],
            "task_fields": TASK_VIEW_FIELDS,
            "run_fields": RUN_VIEW_FIELDS,
            # TaskPolicy（butler/core/cron/policy.py）目前以 dict 落在 policy 字段里，
            # 之前契约引用了 TaskPolicy 却没导出定义，导致 generated.ts 编译不过。
            "task_policy_fields": {
                "allow_domains": "string[]",
                "deny_domains": "string[]",
                "read_only": "boolean",
                "allow_spend": "boolean",
                "max_spend": "number | null",
                "max_actions": "number",
            },
        },
    }


def render(contract: dict) -> str:
    return json.dumps(contract, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="导出 Web 契约")
    parser.add_argument("--check", action="store_true", help="只校验是否与现有文件一致")
    parser.add_argument("--out", default=str(CONTRACT_PATH))
    args = parser.parse_args()

    text = render(build_contract())
    target = Path(args.out)
    if args.check:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if current != text:
            print(f"契约已过期：{target}（重新运行不带 --check 的命令）", file=sys.stderr)
            return 1
        print(f"契约是最新的：{target}")
        return 0

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"已写入 {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
