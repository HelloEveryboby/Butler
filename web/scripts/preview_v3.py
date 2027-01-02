#!/usr/bin/env python3
"""v3 终端工作台预览截图（可复现）。

用法：python3 web/scripts/preview_v3.py [场景名 ...]   # 不传则全部重拍
输出：<chat 目录>/preview/v3-*.png；依赖 playwright + 本机 chromium（默认 /usr/local/bin/chromium）。
"""
import json
import os
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import Page

UI_APP = Path("/home/user/.doubao/agent_mode/workspace/Butler/butler/core/system/ui_app")
NOW = time.time()
SCENARIO: dict = {}
PREF_DEFAULT = {
    "theme": "system",
    "reduceMotion": False,
    "notifyTask": True,
    "notifyApproval": True,
    "notifySystem": True,
    "guided": True,
    "seenVersion": "0.1.0",
    "notifReadAt": 0,
    "clientId": "mock-client-1",
}


def default_prefs(over=None):
    d = dict(PREF_DEFAULT)
    if over:
        d.update(over)
    return d


def money(v):
    return [{"currency": "CNY", "total": v}]


BOOTSTRAP = {
    "version": "0.1.0",
    "llm": {
        "configured": True, "sources": ["config"], "model": "claude-sonnet-4-5",
        "provider": "anthropic", "provider_label": "Anthropic", "key_env": "ANTHROPIC_API_KEY",
        "key_hint": "sk-ant-…7f2a", "providers": [
            {"id": "anthropic", "label": "Anthropic", "key_env": "ANTHROPIC_API_KEY", "model": "claude-sonnet-4-5", "configured": True},
            {"id": "deepseek", "label": "DeepSeek", "key_env": "DEEPSEEK_API_KEY", "model": "deepseek-chat", "configured": False},
            {"id": "doubao", "label": "豆包", "key_env": "ARK_API_KEY", "model": "doubao-seed-1-6", "configured": False},
        ],
    },
    "permission": {"mode": "balanced", "auto_confirm": False, "confirm_enabled": True, "confirm_timeout_seconds": 120},
    "examples": [
        {"title": "整理下载文件夹", "text": "把下载文件夹按月份整理，动之前先列清单", "why": "写入前会先列清单让你确认"},
        {"title": "总结今天的文件改动", "text": "总结今天改过的文件，列成一张清单", "why": "只读，不会动文件"},
        {"title": "订一个每周备份的任务", "text": "每周五 18:00 把 vault 备份到 D 盘", "why": "会先给你看定时计划"},
    ],
    "paths": {"memory": "E:/Butler/memory", "data": "E:/Butler/data"},
    "waiting": 2, "server_time": NOW,
    "screens": [],
    "onboarding": {"items": [
        {"id": "llm", "title": "接入一个模型", "done": True, "detail": "已经接上 Anthropic", "action": "settings"},
        {"id": "chat", "title": "发出第一件事", "done": False, "detail": "在对话里说一件小事", "action": "chat"},
        {"id": "approve", "title": "确认一次动手请求", "done": False, "detail": "看清要动什么再点允许", "action": "today"},
        {"id": "memory", "title": "看一眼记忆", "done": False, "detail": "她记住的事都在这里", "action": "memory"},
    ], "done": 1, "total": 4, "complete": False},
}


def act(kind, ref, title, minutes, status="done", detail="", evidence=None, **kw):
    d = {"kind": kind, "ref": ref, "title": title, "at": NOW - minutes * 60,
         "at_local": f"{int(minutes // 60):02d}:{int(minutes % 60):02d}", "status": status,
         "detail": detail, "evidence": evidence or []}
    d.update(kw)
    return d


TODAY = {
    "date": "1月2日", "weekday": "周五",
    "done": [
        act("run", "r1", "整理桌面截图并归档", 95, "done", "移动 34 个文件到 按项目/ 目录下", ["按项目/但老板截图/"], task_id="t1", duration_ms=48210),
        act("chat", "c1", "解释 har-act 的权限网关", 150, "done", "读了 6 个文件后给出分层说明"),
    ],
    "waiting": [
        act("approval", "a1", "删除 12 个临时文件", 4, "waiting", "move_file × 12", risk="R2", risk_label="会改文件", why="删了之后可以从隔离区还原，但目录结构会变。", tool="move_file"),
    ],
    "active": [
        act("run", "r2", "汇总 12 月账单到表格", 1, "running", "第 2 步 / 共 4 步：写入 billing-12.md", task_id="t2", duration_ms=None),
    ],
    "next": [
        {"task_id": "s1", "name": "每周备份 vault", "at": NOW + 3600 * 5, "at_local": "18:00", "plan": "每周五 18:00", "last_status": "done"},
        {"task_id": "s2", "name": "周报草稿", "at": NOW + 86400, "at_local": "明天 09:00", "plan": "每周一 09:00", "last_status": None},
    ],
    "cost": {"today": money(0.42), "calls": 18, "tokens": 48210, "month": money(6.18), "unpriced_calls": 0},
    "counts": {"done": 2, "failed": 0, "waiting": 1, "active": 1, "next": 2},
    "empty": False, "schedule_error": None,
}

ACTIVITY = {
    "items": TODAY["done"] + TODAY["waiting"] + TODAY["active"], "runs": TODAY["done"][:1],
    "jobs": [], "approvals": TODAY["waiting"],
    "turns": [{"turn": 3, "files": 2, "edits": 5, "paths": ["按项目/但老板截图/a.png", "按项目/但老板截图/b.png"], "at": "今天 16:02"}],
    "turn_count": 1, "window_days": 7, "empty": False,
}

MEMORY = {
    "items": [
        {"id": 1, "task": "整理下载文件夹", "summary": "用户偏好按月份归档下载文件，不要删除任何原始文件。", "tools": ["list_dir", "move_file"], "status": "done", "created_at": NOW - 86400},
        {"id": 2, "task": "回答 har-act 问题", "summary": "她只读，不会替用户改代码；解释偏分层。", "tools": [], "status": "done", "created_at": NOW - 86400 * 2},
        {"id": 3, "task": "每周备份", "summary": "备份到 D 盘，保留最近 4 份。", "tools": ["run_command"], "status": "done", "created_at": NOW - 86400 * 5},
    ],
    "stats": {"count": 3, "latest": NOW - 86400}, "query": "",
    "markdown_excerpt": "# 记忆\n\n## 整理下载文件夹\n用户偏好按月份归档下载文件，不要删除任何原始文件。",
    "memory_dir": "E:/Butler/memory", "empty": False,
}

def period(calls, tokens, cost):
    return {"calls": calls, "tokens": tokens, "prompt_tokens": int(tokens * 0.78), "completion_tokens": int(tokens * 0.22),
            "priced_calls": calls, "unpriced_calls": 0, "cost": money(cost)}

BILLING = {}
BILLING.update(period(122, 482100, 6.18))
BILLING.update({
    "today": period(18, 48210, 0.42), "month": period(122, 482100, 6.18),
    "by_model": [{"model": "claude-sonnet-4-5", "calls": 98, "tokens": 402100, "priced_calls": 98, "cost": money(5.61)},
                 {"model": "deepseek-chat", "calls": 24, "tokens": 80000, "priced_calls": 24, "cost": money(0.57)}],
    "by_task": [{"task": "整理桌面截图并归档", "calls": 31, "tokens": 132000, "cost": money(1.72)},
                {"task": "汇总 12 月账单", "calls": 22, "tokens": 96100, "cost": money(1.28)}],
    "by_day": [{"day": "12-30", "calls": 12, "tokens": 42000, "cost": money(0.55)},
               {"day": "12-31", "calls": 20, "tokens": 82000, "cost": money(1.02)},
               {"day": "01-01", "calls": 15, "tokens": 60100, "cost": money(0.78)},
               {"day": "01-02", "calls": 18, "tokens": 48210, "cost": money(0.42)}],
    "recent": [{"at": NOW - 300, "model": "claude-sonnet-4-5", "task": "汇总 12 月账单", "tokens": 8210, "cost": {"currency": "CNY", "total": 0.11}},
               {"at": NOW - 1900, "model": "claude-sonnet-4-5", "task": "整理桌面截图并归档", "tokens": 12030, "cost": {"currency": "CNY", "total": 0.16}},
               {"at": NOW - 5000, "model": "deepseek-chat", "task": "解释 har-act 的权限网关", "tokens": 6400, "cost": {"currency": "CNY", "total": 0.02}}],
    "window_days": 14, "path": "E:/Butler/data/usage.jsonl", "empty": False,
    "budget": {"max_cost": 50.0, "max_tokens": 2000000, "model": "claude-sonnet-4-5"},
})

SOFTWARE = {
    "items": [
        {"name": "Notepad++", "version": "8.6.9", "publisher": "Don Ho", "install_location": "C:\\Program Files\\Notepad++", "size": 12400000, "size_text": "11.8 MB", "source": "registry", "package": "notepad++"},
        {"name": "Motrix", "version": "1.8.20", "publisher": "agalwood", "install_location": "C:\\Users\\me\\AppData\\Local\\Programs\\Motrix", "size": 188000000, "size_text": "179 MB", "source": "registry", "package": "motrix"},
        {"name": "7-Zip", "version": "24.08", "publisher": "Igor Pavlov", "install_location": "C:\\Program Files\\7-Zip", "size": 5400000, "size_text": "5.2 MB", "source": "registry", "package": "7zip"},
    ],
    "quarantine": [
        {"id": "q1", "reason": "删除后的隔离备份", "created_at": NOW - 7200, "created_text": "今天 15:12", "size": 4300000,
         "entries": [{"origin": "C:\\Temp\\a.tmp", "stored": "q1/a.tmp", "size": 4300000, "kind": "file"}],
         "restored_at": None, "purged_at": None},
    ],
}

SEARCH_DB = [
    {"id": "z-today", "title": "今日", "detail": "2 件已完成 · 1 件等你允许 · 1 件在做", "zone": "today", "kind": "zone"},
    {"id": "ex-1", "title": "整理下载文件夹", "detail": "把下载文件夹按月份整理，动之前先列清单", "zone": "chat", "kind": "action"},
    {"id": "ex-2", "title": "整理桌面截图并归档", "detail": "移动 34 个文件到 按项目/ 目录下", "zone": "activity", "kind": "task"},
    {"id": "z-activity", "title": "活动", "detail": "最近的执行记录与改动", "zone": "activity", "kind": "zone"},
    {"id": "z-memory", "title": "记忆", "detail": "3 条记忆", "zone": "memory", "kind": "zone"},
    {"id": "z-software", "title": "软件", "detail": "卸载与隔离区", "zone": "software", "kind": "zone"},
    {"id": "z-settings", "title": "设置 · 偏好", "detail": "主题、通知、动效", "zone": "settings", "kind": "setting"},
    {"id": "z-billing", "title": "账单", "detail": "今天 ¥0.42 · 本月 ¥6.18", "zone": "billing", "kind": "zone"},
]
NOTIFICATIONS = {"items": [
    {"id": "n1", "kind": "approval", "tone": "warn", "title": "有一件事在等你允许", "detail": "删除 12 个临时文件 · 涉及 move_file", "at": NOW - 240, "zone": "today", "action": "open"},
    {"id": "n2", "kind": "task", "tone": "info", "title": "整理桌面截图并归档 已完成", "detail": "移动 34 个文件到 按项目/ 目录下", "at": NOW - 5700, "zone": "activity", "action": "open"},
    {"id": "n3", "kind": "system", "tone": "bad", "title": "每周备份 上次失败", "detail": "D 盘空间不足，剩 120 MB", "at": NOW - 86400, "zone": "today", "action": "open"},
], "count": 3, "generated_at": NOW}

SESSION = {"hostname": "DESKTOP-BUTLER", "platform": "Windows 11", "python": "3.12.4", "version": "0.1.0",
           "started_at": NOW - 5400, "uptime_seconds": 5400, "data_dir": "E:/Butler/data", "token_mode": "session",
           "sessions": [{"id": "mock-client-1", "ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131", "platform": "Windows", "screen": "1920×1080", "first_seen": NOW - 5400, "last_seen": NOW - 30},
                        {"id": "mock-client-2", "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1)", "platform": "iOS", "screen": "390×844", "first_seen": NOW - 3600, "last_seen": NOW - 120}]}

ABOUT = {"name": "Butler", "version": "0.1.0", "build": {"commit": "c2871d5", "date": "2027-01-02"},
         "python": "3.12.4", "platform": "Windows 11 / x86_64", "hostname": "DESKTOP-BUTLER",
         "data_dir": "E:/Butler/data", "memory_dir": "E:/Butler/memory", "license": "MIT",
         "links": {"repo": "https://github.com/HelloEveryboby/Butler", "issues": "https://github.com/HelloEveryboby/Butler/issues"},
         "changelog": [
             {"version": "0.1.0", "date": "2027-01-02", "items": ["桌面面板改成终端工作台：左侧导航、主区一次一页", "对话页全高，输入框固定在底部", "去掉玻璃与渐变，只保留一个橙色强调色"]},
             {"version": "0.1.0-beta.2", "date": "2026-12-30", "items": ["客户端壳层：搜索、通知、个人中心、帮助、反馈", "首次引导改用清单"]},
         ], "started_at": NOW - 5400}

CHAT_STATE = {"polls": 0}

APPROVAL = {"id": "a1", "created_at": NOW - 240, "tool": "move_file", "arguments": {"src": "C:\\Temp\\a.tmp", "dst": "E:\\Trash\\a.tmp"},
            "summary": "删除 12 个临时文件", "risk": "R2", "risk_label": "会改文件",
            "why": "删了之后可以从隔离区还原，但目录结构会变。", "status": "pending", "session_id": "s1", "job_id": "j1"}


def job(status="running", polls=0):
    steps = [
        {"kind": "read", "title": "读取 下载 文件夹", "detail": "list_dir → 34 个文件，按修改时间从旧到新排", "at": NOW - 60},
        {"kind": "think", "title": "按月份分组", "detail": "2026-09 · 8 个；2026-10 · 11 个；2026-11 · 9 个；2026-12 · 6 个", "at": NOW - 50},
        {"kind": "tool", "title": "move_file × 12", "detail": "C:\\Temp\\a.tmp → E:\\Trash\\a.tmp（等确认）", "at": NOW - 40},
        {"kind": "finish", "title": "收尾", "detail": "写入整理清单.md", "at": NOW - 30},
    ]
    return {
        "job_id": "j1", "text": "把下载文件夹按月份整理，动之前先列清单", "session_id": "s1", "status": status,
        "started_at": NOW - 70, "ended_at": NOW if status in ("done", "waiting_confirm") else None,
        "result": "已整理 34 个文件到 4 个月份目录。删掉的临时文件在隔离区可还原。" if status == "done" else "",
        "stop_reason": "", "error": "",
        "usage": {"tokens": 8210, "calls": 4} if status == "done" else {},
        "pending": [APPROVAL] if status == "waiting_confirm" else [],
        "steps": steps[: (2 if polls == 0 else len(steps))] if status != "done" else steps,
        "step_count": len(steps),
        "turns": [{"turn": 1, "files": 2, "edits": 3, "paths": ["下载/整理清单.md", "下载/2026-12/~.tmp"], "at": "今天 16:21"}] if status == "done" else [],
        "changed_files": 2 if status == "done" else 0,
    }


def handle_action(module, action, payload):
    if module != "ui":
        return {"success": True, "tasks": [], "runs": []}
    if action == "bootstrap":
        return {"success": True, **BOOTSTRAP}
    if action == "today":
        return {"success": True, **TODAY}
    if action == "activity":
        return {"success": True, **ACTIVITY}
    if action == "memory/list":
        return {"success": True, **MEMORY}
    if action == "billing":
        return {"success": True, **BILLING}
    if action == "software/list":
        q = str(payload.get("query") or "").strip().lower()
        items = [i for i in SOFTWARE["items"] if not q or q in i["name"].lower()]
        return {"success": True, "items": items}
    if action == "software/quarantine":
        return {"success": True, "items": SOFTWARE["quarantine"]}
    if action == "chat/history":
        return {"success": True, "jobs": []}
    if action == "chat/start":
        CHAT_STATE["polls"] = 0
        return {"success": True, "job": job("running", 0)}
    if action == "chat/poll":
        CHAT_STATE["polls"] += 1
        n = CHAT_STATE["polls"]
        if n == 1:
            return {"success": True, "job": job("running", 1)}
        if n == 2:
            return {"success": True, "job": job("waiting_confirm", 2)}
        return {"success": True, "job": job("done", 3)}
    if action == "search":
        q = str(payload.get("query") or "").strip()
        hits = [h for h in SEARCH_DB if q in h["title"] or q in h["detail"] or q in h["kind"]]
        groups = {}
        for hit in hits:
            groups.setdefault(hit["kind"] if hit["kind"] != "setting" else "setting", []).append(hit)
        titles = {"zone": "页面", "setting": "设置项"}
        return {"success": True, "query": q, "groups": [{"id": k, "title": titles.get(k, k), "items": v} for k, v in groups.items()], "total": len(hits)}
    if action == "notifications":
        return {"success": True, **NOTIFICATIONS}
    if action == "session":
        return {"success": True, **SESSION}
    if action == "about":
        return {"success": True, **ABOUT}
    if action == "feedback":
        return {"success": True, "id": "fb-1", "created_at": NOW, "path": "E:/Butler/data/feedback.jsonl"}
    if action in ("approvals/respond", "chat/stop", "session/revoke", "settings/llm/save"):
        return {"success": True}
    return {"success": True}


def setup_page(page: Page):
    """把所有请求截下来：/api/features/* 走 mock，其余走 ui_app 静态文件。"""
    import base64

    def route_handler(route):
        req = route.request
        url = req.url
        m = re.search(r"/api/features/([a-z]+)/([a-z_/]+)", url)
        if m:
            payload = {}
            try:
                payload = json.loads(req.post_data or "{}")
            except Exception:
                pass
            if SCENARIO.get("unauth"):
                return route.fulfill(status=401, content_type="application/json", body=json.dumps({"detail": "Unauthorized"}))
            if SCENARIO.get("offline"):
                return route.abort("failed")
            if SCENARIO.get("onboard"):
                data = handle_action(m.group(1), m.group(2), payload)
                if m.group(2) == "bootstrap":
                    data["onboarding"] = {"items": [
                        {"id": "llm", "title": "接入一个模型", "done": True, "detail": "已经接上 Anthropic", "action": "settings"},
                        {"id": "chat", "title": "发出第一件事", "done": False, "detail": "在对话里说一件小事", "action": "chat"},
                        {"id": "approve", "title": "确认一次动手请求", "done": False, "detail": "看清要动什么再点允许", "action": "today"},
                        {"id": "memory", "title": "看一眼记忆", "done": False, "detail": "她记住的事都在这里", "action": "memory"},
                    ], "done": 1, "total": 4, "complete": False}
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(data, ensure_ascii=False))
            data = handle_action(m.group(1), m.group(2), payload)
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(data, ensure_ascii=False))
        if "/api/music/status" in url:
            return route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True}))
        if "/ui/music/" in url:
            html = """<!doctype html><meta charset=utf-8><style>html,body{margin:0;height:100%;background:#0b0b0c;color:#e6e6e9;font:13px/1.6 ui-monospace,monospace;display:flex;align-items:center;justify-content:center}div{border:1px solid #1f1f23;border-radius:8px;padding:24px 32px;text-align:center}span{color:#8b8b94;font-size:11px}</style><div>♪ 音乐播放器（/ui/music/ 内部页面）<br><span>这里是独立打包的播放器，嵌入即用</span></div>"""
            return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
        path = re.sub(r"^https?://[^/]+", "", url).split("?")[0]
        if path in ("", "/", "/index.html"):
            path = "/index.html"
        f = UI_APP / path.lstrip("/")
        if f.is_file():
            ctype = "text/html; charset=utf-8"
            if f.suffix == ".js":
                ctype = "text/javascript; charset=utf-8"
            elif f.suffix == ".css":
                ctype = "text/css; charset=utf-8"
            return route.fulfill(status=200, content_type=ctype, body=f.read_bytes())
        return route.fulfill(status=404, content_type="text/plain", body="not found")

    page.route("**/*", route_handler)


from playwright.sync_api import sync_playwright  # noqa: E402

OUT = Path(os.environ.get("BUTLER_PREVIEW_DIR", "/home/user/Doubao/chats/38463208118513410/preview"))
OUT.mkdir(parents=True, exist_ok=True)


def shoot(name, width=1440, height=900, scheme="dark", hash_="#/chat", prefs=None, scenario=None, action=None,
          wait=1600, mobile=False, dsf=None, draft=True):
    SCENARIO.clear()
    SCENARIO.update(scenario or {})
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": width, "height": height}, color_scheme=scheme,
                                  device_scale_factor=dsf if dsf is not None else (2 if mobile else 1),
                                  is_mobile=mobile, has_touch=mobile)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(f"[{m.type}] {m.text}") if m.type == "error" else None)
        prefs_json = json.dumps(default_prefs(prefs), ensure_ascii=False)
        page.add_init_script(
            "try{"
            f"sessionStorage.setItem('butler.ui.draft', {json.dumps('把下载文件夹按月份整理，动之前先列清单' if draft else '')});"
            f"if(!localStorage.getItem('butler.ui.prefs')) localStorage.setItem('butler.ui.prefs', {json.dumps(prefs_json)});"
            "}catch(e){}"
        )
        setup_page(page)
        page.goto(f"http://mock.local/index.html#t=demo-token{hash_}", wait_until="networkidle")
        page.wait_for_timeout(wait)
        if action:
            action(page)
            page.wait_for_timeout(900)
        page.screenshot(path=str(OUT / f"v3-{name}.png"))
        print(name, "ERRORS:", errors[:4]) if errors else print(name, "ok")
        browser.close()


def act_chat_live(page):
    page.wait_for_selector("#chat-input")
    page.fill("#chat-input", "把下载文件夹按月份整理，动之前先列清单")
    page.click("#chat-send")
    page.wait_for_timeout(4200)  # 0 → running → waiting_confirm


def act_search(page):
    page.click("#btn-search")
    page.wait_for_timeout(300)
    page.fill(".search-input", "下载")


def act_notifications(page):
    page.click("#btn-bell")


def act_profile(page):
    page.click("#btn-avatar")
    page.wait_for_timeout(250)
    page.click(".user-menu .menu-item:has-text('个人中心')")


def act_help(page):
    page.click("#btn-avatar")
    page.wait_for_timeout(250)
    page.click(".user-menu .menu-item:has-text('帮助')")


def act_about(page):
    page.click("#btn-avatar")
    page.wait_for_timeout(250)
    page.click(".user-menu .menu-item:has-text('关于')")


def main():
    only = sys.argv[1:] if len(sys.argv) > 1 else None
    jobs = {
        "chat-empty-dark": lambda: shoot("chat-empty-dark", scheme="dark", hash_="#/chat", draft=False),
        "chat-empty-light": lambda: shoot("chat-empty-light", scheme="light", hash_="#/chat", draft=False),
        "chat-live-dark": lambda: shoot("chat-live-dark", scheme="dark", hash_="#/chat", action=act_chat_live, draft=False, wait=1500),
        "chat-live-light": lambda: shoot("chat-live-light", scheme="light", hash_="#/chat", action=act_chat_live, draft=False, wait=1500),
        "today-dark": lambda: shoot("today-dark", scheme="dark", hash_="#/today"),
        "today-light": lambda: shoot("today-light", scheme="light", hash_="#/today"),
        "activity-dark": lambda: shoot("activity-dark", scheme="dark", hash_="#/activity"),
        "memory-dark": lambda: shoot("memory-dark", scheme="dark", hash_="#/memory"),
        "billing-dark": lambda: shoot("billing-dark", scheme="dark", hash_="#/billing"),
        "software-dark": lambda: shoot("software-dark", scheme="dark", hash_="#/software"),
        "music-dark": lambda: shoot("music-dark", scheme="dark", hash_="#/music"),
        "search-dark": lambda: shoot("search-dark", scheme="dark", hash_="#/chat", action=act_search),
        "notifications-dark": lambda: shoot("notifications-dark", scheme="dark", hash_="#/chat", action=act_notifications),
        "profile-dark": lambda: shoot("profile-dark", scheme="dark", hash_="#/chat", action=act_profile),
        "help-dark": lambda: shoot("help-dark", scheme="dark", hash_="#/chat", action=act_help),
        "about-dark": lambda: shoot("about-dark", scheme="dark", hash_="#/chat", action=act_about),
        "onboarding-dark": lambda: shoot("onboarding-dark", scheme="dark", hash_="#/chat", scenario={"onboard": True}, prefs={"guided": False}),
        "connect": lambda: shoot("connect", scheme="dark", hash_="", scenario={"unauth": True}, draft=False),
        "network": lambda: shoot("network", scheme="dark", hash_="", scenario={"offline": True}, draft=False),
        "404-dark": lambda: shoot("404-dark", scheme="dark", hash_="#/nope", draft=False),

        "profile-light": lambda: shoot("profile-light", scheme="light", hash_="#/chat", action=act_profile),
        "onboarding-light": lambda: shoot("onboarding-light", scheme="light", hash_="#/chat", scenario={"onboard": True}, prefs={"guided": False}),
        "chat-mobile-dark": lambda: shoot("chat-mobile-dark", width=390, height=844, scheme="dark", hash_="#/chat", mobile=True),
        "today-mobile-light": lambda: shoot("today-mobile-light", width=390, height=844, scheme="light", hash_="#/today", mobile=True),
    }
    for key, fn in jobs.items():
        if only and key not in only:
            continue
        fn()


if __name__ == "__main__":
    main()
