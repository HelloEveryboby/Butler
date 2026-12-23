#!/usr/bin/env python3

import argparse
import logging
import sys
from pathlib import Path

# 禁用冗余日志
logging.basicConfig(level=logging.WARNING)

# 确保项目根目录在 sys.path 中
project_root = Path(__file__).resolve().parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

# 加载本地外部库
lib_path = project_root / "lib_external"
if lib_path.exists():
    import site

    site.addsitedir(str(lib_path))


_SKILL_ONLY_COMMANDS: set[str] = set()


def _run_skill_command(skill_manager, name: str, argv: list[str]) -> None:
    """执行一个技能命令：第一个非选项词是 action，其余 --k v 变成参数。"""
    action = "run"
    params: dict[str, object] = {}
    i = 0
    while i < len(argv):
        token = argv[i]
        if token.startswith("--"):
            key = token[2:].replace("-", "_")
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                params[key] = argv[i + 1]
                i += 2
            else:
                params[key] = True
                i += 1
        elif action == "run" and not params:
            action = token
            i += 1
        else:
            params.setdefault("text", token)
            i += 1

    # `--action add` 这种写法：把 action 取出来当动作，而不是重复传给 execute
    action = str(params.pop("action", action))

    try:
        result = skill_manager.execute(name, action, **params)
    except Exception as exc:  # noqa: BLE001 - 技能内部错误要原样告诉用户
        print(f"💥 {name} 执行失败: {exc}")
        return
    print(f"✅ 执行结果 ({name}:{action}):\n{result}")


def main():
    parser = argparse.ArgumentParser(
        description="Butler 统一命令行入口 (CLI) - 极客与专业用户的利器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例用法:
  python butler_cli.py crawl --url http://example.com
  python butler_cli.py email --send --to user@example.com --subject "Hello" --body "World"
  python butler_cli.py image-search --query "猫咪"
  python butler_cli.py encrypt --path secret.txt --algo AES
  python butler_cli.py translate --text "Hello world"
  python butler_cli.py monitor
  python butler_cli.py skill list
  python butler_cli.py skill run butler_expert
  python butler_cli.py skill info format_convert
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="可用子命令")

    # 1. 爬虫 (Crawl)
    crawl_parser = subparsers.add_parser("crawl", help="网页数据爬取与搜索")
    crawl_parser.add_argument("--url", help="直接爬取的网页地址")
    crawl_parser.add_argument("--query", help="通过搜索引擎搜索并爬取的关键词")
    crawl_parser.add_argument(
        "--type", choices=["image", "video"], default="image", help="资源类型 (默认: image)"
    )

    # 2. 邮件 (Email)
    email_parser = subparsers.add_parser("email", help="邮箱助手：发送、接收与管理")
    email_parser.add_argument("--send", action="store_true", help="发送新邮件")
    email_parser.add_argument("--receive", action="store_true", help="检查未读邮件")
    email_parser.add_argument("--to", help="收件人地址")
    email_parser.add_argument("--subject", help="邮件主题")
    email_parser.add_argument("--body", help="邮件正文")

    # 3. 图片搜索 (Image Search)
    img_parser = subparsers.add_parser("image-search", help="图片搜索与识别")
    img_parser.add_argument("--query", help="关键词搜图")
    img_parser.add_argument("--path", help="本地图片或文件夹路径")
    img_parser.add_argument(
        "--mode",
        choices=["local", "batch"],
        default="local",
        help="本地模式 (local) 或 批量以图搜图 (batch)",
    )

    # 4. 加解密 (Crypto)
    enc_parser = subparsers.add_parser("encrypt", help="对称加密文件")
    enc_parser.add_argument("--path", required=True, help="待加密文件路径")
    enc_parser.add_argument("--algo", choices=["AES", "DES"], default="AES", help="加密算法")

    dec_parser = subparsers.add_parser("decrypt", help="对称解密文件")
    dec_parser.add_argument("--path", required=True, help="待解密文件路径")
    dec_parser.add_argument("--algo", choices=["AES", "DES"], default="AES", help="解密算法")

    # 5. 天气 (Weather)
    weather_parser = subparsers.add_parser("weather", help="实时天气查询")
    weather_parser.add_argument("city", help="城市名称 (如: 北京)")

    # 6. 文件转换 (Convert)
    convert_parser = subparsers.add_parser("convert", help="文档/图片格式转换")
    convert_parser.add_argument("--input", required=True, help="输入文件路径")
    convert_parser.add_argument("--output", required=True, help="输出文件路径")

    # 7. 翻译 (Translate)
    trans_parser = subparsers.add_parser("translate", help="多模态智能翻译")
    trans_parser.add_argument("--text", help="待翻译文字")
    trans_parser.add_argument("--file", help="待翻译文件路径")
    trans_parser.add_argument("--url", help="待翻译网页地址")

    # 8. 系统监控 (Monitor)
    subparsers.add_parser("monitor", help="系统健康监控与自愈报告")

    # 9. 系统审计 (Audit)
    audit_parser = subparsers.add_parser("audit", help="高性能系统与安全审计自检")
    audit_parser.add_argument("--dir", help="审计目标目录")
    audit_parser.add_argument(
        "--security",
        action="store_true",
        help="执行系统安全自检审计并生成 SECURITY_AUDIT_REPORT.md 报告",
    )

    # 10. 依赖管理 (Dependency)
    dep_parser = subparsers.add_parser("dependency", help="项目环境与依赖库管理")
    dep_parser.add_argument(
        "op", choices=["install", "install_all", "setup_runtime"], help="操作类型"
    )
    dep_parser.add_argument("--package", help="特定的包名 (仅用于 install 操作)")

    # 11. 文件管理 (File)
    file_parser = subparsers.add_parser("file", help="基础文件操作")
    file_parser.add_argument(
        "--op", choices=["create", "read", "delete", "list"], required=True, help="操作类型"
    )
    file_parser.add_argument("--path", required=True, help="目标路径")
    file_parser.add_argument("--content", help="写入的内容 (仅用于 create)")

    # 12. 技能管理 (Skills) - catalog=本地目录; 其余包装 npx skills
    skills_parser = subparsers.add_parser(
        "skills", help="技能库管理 (catalog=生成/浏览本地技能目录; 其余集成 npx skills)"
    )
    skills_parser.add_argument(
        "op",
        nargs="?",
        choices=["add", "remove", "list", "find", "catalog"],
        default=None,
        help="操作类型 (缺省: 浏览本地技能目录)",
    )
    skills_parser.add_argument("extra_args", nargs=argparse.REMAINDER, help="npx skills 的原生参数")

    # 13. 诊断 (Doctor)
    subparsers.add_parser("doctor", help="系统诊断与预检 (Doctor Mode)")

    # 14. 配置 AI 服务商 (config)
    config_parser = subparsers.add_parser("config", help="交互式配置 AI 服务商与密钥")
    config_parser.add_argument(
        "sub", nargs="?", default="", help="子命令: show (查看) / check (健康检查)"
    )

    # 14b. 首次配置向导 (init)
    init_parser = subparsers.add_parser(
        "init", help="首次配置向导 (3 分钟上手: 选服务商 + Key 校验 + 示例任务)"
    )
    init_parser.add_argument("--skip-check", action="store_true", help="跳过 API 连通性校验")

    # 15. TUI 终端界面
    tui_parser = subparsers.add_parser("tui", help="启动 Butler TUI 终端用户界面")
    tui_parser.add_argument("--headless", action="store_true", help="无头模式 (仅 API 服务)")

    # 15b. 打开面板 (open)：一条命令拿到带令牌的地址
    open_parser = subparsers.add_parser(
        "open", help="打开网页面板（今日 / 对话 / 活动 / 记忆 / 账单 / 软件 / 音乐）"
    )
    open_parser.add_argument("--print", action="store_true", help="只打印地址，不自动打开浏览器")
    open_parser.add_argument("--path", default="/ui/app/", help="面板路径，默认 /ui/app/")
    open_parser.add_argument("--new-token", action="store_true", help="重新生成访问令牌")

    # 15b2. 本地音乐：曲库扫描 / 浏览器 / 独立窗口（与面板第七屏共用一套内核）
    music_parser = subparsers.add_parser(
        "music", help="本地音乐播放器：扫描曲库 / --open 浏览器 / --desktop 独立窗口"
    )
    music_parser.add_argument("path", nargs="?", default=None, help="要加入并扫描的音乐目录")
    music_parser.add_argument("--folders", nargs="*", default=[], help="一次加入多个目录")
    music_parser.add_argument("--scan", action="store_true", help="扫描（不传目录就扫已配置的）")
    music_parser.add_argument("--open", action="store_true", help="用浏览器打开播放器")
    music_parser.add_argument(
        "--desktop", action="store_true", help="打开独立桌面窗口（pywebview）"
    )
    music_parser.add_argument(
        "--tray", action="store_true", help="桌面窗口带托盘（需要 pystray + pillow）"
    )

    # 15c. 软件盘点与深度卸载（先出计划，再按勾选移入隔离区）
    app_parser = subparsers.add_parser(
        "app", help="软件盘点与深度卸载 (list/plan/remove/quarantine)"
    )
    app_parser.add_argument(
        "app_args",
        nargs=argparse.REMAINDER,
        help="子命令 (list/plan/remove/quarantine/restore/purge)",
    )

    # 15d. 自升级（先看版本 → 校验清单 → 备份 → 落地 → 失败回滚）
    upgrade_parser = subparsers.add_parser(
        "upgrade", help="自升级：status / check / apply / rollback / backups"
    )
    upgrade_parser.add_argument(
        "sub",
        nargs="?",
        default="status",
        choices=["status", "check", "apply", "rollback", "backups"],
        help="默认 status",
    )
    upgrade_parser.add_argument("--from-zip", dest="from_zip", help="本地发布包 .zip")
    upgrade_parser.add_argument("--manifest", help="发布清单 manifest.json（逐文件 SHA-256）")
    upgrade_parser.add_argument(
        "--allow-downgrade", action="store_true", help="允许降级（默认拒绝）"
    )
    upgrade_parser.add_argument("--dry-run", action="store_true", help="只预演，不写任何文件")
    upgrade_parser.add_argument("--yes", action="store_true", help="跳过确认")
    upgrade_parser.add_argument("--id", help="回滚到指定备份")

    # 16. 技能独立运行器 (Skill Runner) - Linux 风格
    skill_parser = subparsers.add_parser("skill", help="技能独立运行器 (One Folder = One Skill)")
    skill_parser.add_argument(
        "skill_args", nargs=argparse.REMAINDER, help="技能子命令 (list/run/info/help)"
    )

    # 17. 辅助工具 (Tool) - Linux 风格
    tool_parser = subparsers.add_parser("tool", help="辅助工具 (read/write/edit/bash 等)")
    tool_parser.add_argument("tool_args", nargs=argparse.REMAINDER, help="工具子命令 (list/run)")

    # 17.5 子代理 (Subagent) - Claude Code 同款隔离上下文委派
    subagent_parser = subparsers.add_parser("subagent", help="子代理 (list/show/run/new/dirs)")
    subagent_parser.add_argument(
        "subagent_args", nargs=argparse.REMAINDER, help="子代理子命令 (list/show/run/new/dirs)"
    )

    # 18. 插件包管理 (Plugin) - 兼容 dsh / Claude Code 声明式资产
    plugin_parser = subparsers.add_parser(
        "plugin", help="插件包管理 (兼容 dsh / Claude Code 技能插件)"
    )
    plugin_parser.add_argument(
        "plugin_args", nargs=argparse.REMAINDER, help="插件子命令 (add/list/info/remove)"
    )

    # 18.5 dsh 插件市场 - 无需安装官方 dsh 也能搜/装/启停
    dsh_parser = subparsers.add_parser(
        "dsh", help="dsh 插件市场 (search/install/list/info/enable/disable)"
    )
    dsh_parser.add_argument("dsh_args", nargs=argparse.REMAINDER, help="dsh 子命令与参数")

    # 19. 下载器 (Download / 下载) - Linux 风格
    dl_parser = subparsers.add_parser("download", help="Linux 风格 CLI / TUI 资源下载器")
    dl_parser.add_argument("url", help="要下载的资源 URL 链接")
    dl_parser.add_argument(
        "pos_output", nargs="?", default=None, help="目标保存目录 (可选，默认为 ./download/)"
    )
    dl_parser.add_argument("-o", "--output", dest="flag_output", default=None, help="目标保存目录")
    dl_parser.add_argument("-d", "--daemon", action="store_true", help="是否后台守护进程形式下载")

    dl_zh_parser = subparsers.add_parser("下载", help="Linux 风格 CLI / TUI 资源下载器 (中文别名)")
    dl_zh_parser.add_argument("url", help="要下载的资源 URL 链接")
    dl_zh_parser.add_argument(
        "pos_output", nargs="?", default=None, help="目标保存目录 (可选，默认为 ./download/)"
    )
    dl_zh_parser.add_argument(
        "-o", "--output", dest="flag_output", default=None, help="目标保存目录"
    )
    dl_zh_parser.add_argument(
        "-d", "--daemon", action="store_true", help="是否后台守护进程形式下载"
    )

    # --- 动态加载自定义技能 ---
    try:
        from butler.core.skill_manager import SkillManager

        skill_manager = SkillManager()
        skill_manager.load_skills()

        # 获取已定义的子命令列表，避免重复定义
        existing_commands = list(subparsers.choices.keys())
        # 既不是内置命令、又在技能清单里的，走独立的参数解析（见 _run_skill_command）
        global _SKILL_ONLY_COMMANDS
        _SKILL_ONLY_COMMANDS = set(skill_manager.manifests) - set(existing_commands)

        for skill_id, manifest in skill_manager.manifests.items():
            if skill_id not in existing_commands:
                s_parser = subparsers.add_parser(
                    skill_id, help=f"[自定义技能] {manifest.get('description', '')}"
                )
                s_parser.add_argument(
                    "action", nargs="?", default="run", help="执行动作 (默认: run)"
                )
                s_parser.add_argument(
                    "extra_args", nargs=argparse.REMAINDER, help="自定义参数 (格式: --key value)"
                )
    except Exception as e:
        print(f"⚠️ 加载自定义技能时出错: {e}", file=sys.stderr)
        skill_manager = None

    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    # 纯技能命令自带 `--key value` 风格参数，argparse 会把选项值误当成位置参数，
    # 这里直接接管，避免 "未知动作: 今晚吃什么" 这类错位。
    if len(sys.argv) > 2 and sys.argv[1] in _SKILL_ONLY_COMMANDS:
        _run_skill_command(skill_manager, sys.argv[1], sys.argv[2:])
        return

    args = parser.parse_args()

    try:
        if args.command == "crawl":
            from package.network.crawler import run as crawl_run

            crawl_run(url=args.url, search_query=args.query, type=args.type)

        elif args.command == "email":
            from package.network.e_mail import EmailAssistant

            assistant = EmailAssistant()
            if args.send:
                if not args.to or not args.subject or not args.body:
                    print("❌ 错误: 发送邮件需要 --to, --subject 和 --body 参数。")
                else:
                    assistant.send_email(args.subject, args.body, args.to)
            elif args.receive:
                emails = assistant.fetch_unread_emails()
                assistant.display_emails(emails)
            else:
                print("ℹ️ 请指定 --send 或 --receive。")

        elif args.command == "image-search":
            from package.network.image_search_tool import run as img_run

            img_run(query=args.query, path=args.path, mode=args.mode)

        elif args.command == "encrypt":
            import getpass

            from package.security.encrypt import DualLayerEncryptor

            core_code = getpass.getpass("请输入 6 位核心码: ")
            DualLayerEncryptor().encrypt_file(args.path, core_code)

        elif args.command == "decrypt":
            import getpass

            from package.security.encrypt import DualLayerEncryptor

            core_code = getpass.getpass("请输入 6 位核心码: ")
            DualLayerEncryptor().decrypt_file(args.path, core_code)

        elif args.command == "weather":
            from package.network.weather import get_weather_from_web

            res = get_weather_from_web(args.city)
            if res:
                print(f"☀️ {args.city} 天气状况:")
                for k, v in res.items():
                    print(f"  {k}: {v}")
            else:
                print("❌ 无法获取天气信息。")

        elif args.command == "convert":
            from package.document.file_converter import run as conv_run

            try:
                conv_run(input_file=args.input, output_file=args.output, output_folder="")
            except FileNotFoundError as exc:
                print(f"❌ 找不到文件：{exc.filename or args.input}")
            except RuntimeError as exc:  # 缺 pandoc / 缺可选依赖，只报原因不抛栈
                print(f"❌ {exc}")

        elif args.command == "translate":
            from package.document.translators import (
                translate_file,
                translate_text,
                translate_website,
            )

            try:
                if args.text:
                    print(f"🌐 翻译结果:\n{translate_text(args.text)}")
                elif args.file:
                    output = args.file + ".translated.txt"
                    translate_file(args.file, output)
                    print(f"🌐 已写入 {output}")
                elif args.url:
                    translate_website(args.url)
                else:
                    print("ℹ️ 请提供 --text, --file 或 --url。")
            except RuntimeError as exc:  # 翻译源不可用 / 全部降级失败
                print(f"❌ 翻译失败：{exc}")

        elif args.command == "monitor":
            from package.core_utils.health_monitor import run as monitor_run

            monitor_run()

        elif args.command == "audit":
            if args.security:
                from butler.core.sec_utils.audit import run_security_audit

                res = run_security_audit()
                print(res)
            else:
                from package.core_utils.system_executor_tool import run as audit_run

                audit_run(dir=args.dir)

        elif args.command == "dependency":
            from package.core_utils.dependency_manager import run as dep_run

            result = dep_run(command=args.op, package=args.package)
            print(result)

        elif args.command == "file":
            from package.file_system.file_manager import FileManager

            fm = FileManager()
            if args.op == "create":
                success, msg = fm.create_file(args.path, args.content or "")
                print(msg)
            elif args.op == "read":
                success, content = fm.read_file(args.path)
                print(content if success else f"❌ {content}")
            elif args.op == "delete":
                success, msg = fm.delete_file(args.path)
                print(msg)
            elif args.op == "list":
                success, items = fm.list_directory(args.path)
                if success:
                    print(f"📂 {args.path} 中的内容:")
                    for item in items:
                        print(f"  - {item}")
                else:
                    print(f"❌ {items}")

        elif args.command == "skills":
            root = Path(__file__).resolve().parent
            if args.op in (None, "catalog"):
                import subprocess as _sp

                gen = root / "scripts" / "gen_skill_catalog.py"
                if args.op == "catalog":
                    _sp.run([sys.executable, str(gen)])
                cat = root / "skills" / "CATALOG.md"
                if cat.exists():
                    print(cat.read_text(encoding="utf-8")[:3000])
                print(f"\n📖 完整目录: {cat}")
                print(
                    "💡 butler skill info <名> 查看详情 / butler skill run <名> 运行 / butler skills catalog 重新生成"
                )
            else:
                import subprocess

                cmd = ["npx", "-y", "skills", args.op] + args.extra_args
                print(f"🚀 执行命令: {' '.join(cmd)}")
                subprocess.run(cmd)

        elif args.command == "doctor":
            from butler.core.doctor import run_doctor

            run_doctor()

        elif args.command == "config":
            from butler.cli.config_cmd import run_config

            run_config(getattr(args, "sub", ""))

        elif args.command == "init":
            from butler.cli.init_cmd import run_init

            run_init(skip_check=getattr(args, "skip_check", False))

        elif args.command == "tui":
            from butler.tui.main import run_tui

            run_tui()

        elif args.command == "open":
            from butler.cli.open_cmd import run_open

            run_open(
                print_only=bool(getattr(args, "print", False)),
                path=str(getattr(args, "path", "/ui/app/") or "/ui/app/"),
                refresh_token=bool(getattr(args, "new_token", False)),
            )

        elif args.command == "app":
            from butler.core.system.geek_uninstaller.cli import main as app_main

            return app_main(getattr(args, "app_args", []) or [])

        elif args.command == "music":
            from butler.cli.music_cmd import run_music

            return run_music(args)

        elif args.command == "upgrade":
            from butler.cli.upgrade_cmd import run_upgrade

            return run_upgrade(args)

        elif args.command == "skill":
            from butler.cli.skill_cmd import build_parser

            skill_parser = build_parser()
            skill_args_list = getattr(args, "skill_args", []) or []
            skill_ns = skill_parser.parse_args(skill_args_list)
            func = getattr(skill_ns, "func", None)
            if func:
                sys.exit(func(skill_ns))
            else:
                skill_parser.print_help()
                sys.exit(0)

        elif args.command == "subagent":
            from butler.cli.subagent_cmd import run as subagent_run

            sys.exit(subagent_run(getattr(args, "subagent_args", []) or []))

        elif args.command == "dsh":
            from butler.cli.dsh_cmd import main as dsh_main

            sys.exit(dsh_main(getattr(args, "dsh_args", []) or []))

        elif args.command == "plugin":
            from butler.cli.plugin_cmd import build_parser

            plugin_parser = build_parser()
            plugin_args_list = getattr(args, "plugin_args", []) or []
            plugin_ns = plugin_parser.parse_args(plugin_args_list)
            func = getattr(plugin_ns, "func", None)
            if func:
                sys.exit(func(plugin_ns))
            else:
                plugin_parser.print_help()
                sys.exit(0)

        elif args.command == "tool":
            from butler.cli.tool_cmd import build_parser

            tool_parser = build_parser()
            tool_args_list = getattr(args, "tool_args", []) or []
            tool_ns = tool_parser.parse_args(tool_args_list)
            func = getattr(tool_ns, "func", None)
            if func:
                sys.exit(func(tool_ns))
            else:
                tool_parser.print_help()
                sys.exit(0)

        elif args.command in ["download", "下载"]:
            try:
                from downloader.cli import download_cli
            except ImportError:
                # downloader 是外部可选后端；缺失时按设计给出明确指引，而不是抛 traceback
                print(
                    "❌ 资源下载器后端 (downloader) 未安装；请安装该独立包，"
                    "或改用 network.download（Aria2 下载管理器）"
                )
                sys.exit(1)
            target_out = getattr(args, "flag_output", None) or getattr(args, "pos_output", None)
            download_cli(args.url, output_dir=target_out, daemon=getattr(args, "daemon", False))

        # --- 处理动态技能调用 ---
        elif skill_manager and args.command in skill_manager.manifests:
            # 解析额外参数
            extra_params = {}
            if hasattr(args, "extra_args") and args.extra_args:
                i = 0
                while i < len(args.extra_args):
                    arg = args.extra_args[i]
                    if arg.startswith("--"):
                        key = arg[2:]
                        if i + 1 < len(args.extra_args) and not args.extra_args[i + 1].startswith(
                            "--"
                        ):
                            extra_params[key] = args.extra_args[i + 1]
                            i += 2
                        else:
                            extra_params[key] = True
                            i += 1
                    else:
                        i += 1

            # 执行技能
            result = skill_manager.execute(args.command, args.action, **extra_params)
            print(f"✅ 执行结果 ({args.command}:{args.action}):\n{result}")

    except Exception as e:
        print(f"💥 执行过程中发生错误: {e}", file=sys.stderr)
        import traceback

        traceback.print_exc()


if __name__ == "__main__":
    main()
