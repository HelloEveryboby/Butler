"""TUI 视图组装：把屏幕画出来、把消息贴到对话区。

从 ``butler/tui/main.py`` 拆出来的第三批，共 6 个方法：
``compose``（主布局）/ ``_mount_tool_buttons``（工具按钮网格）/
``_set_view``（切屏）/ ``_refresh_skills``（刷新技能列表）/
``_build_settings_html``（设置页 HTML）/ ``_append_chat``（追加对话气泡）。

这一批只碰控件和渲染，不碰命令解析与工具执行，改样式不会牵连执行链。
"""

from __future__ import annotations

import contextlib

from rich.text import Text
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    DataTable,
    Input,
    Label,
    ListItem,
    ListView,
    Select,
    Static,
    Tab,
    Tabs,
    Tree,
)

from butler.tui.content_panels import ReaderPanel, ScanPanel
from butler.tui.design import (
    MIST_DARK,
    BrandBar,
    StatusLine,
    clip_line,
    indent_block,
    message_prefix,
    strip_emoji,
    theme_markup,
)
from butler.tui.widgets import RateSlider


class ViewLayoutMixin:
    """屏幕布局与对话区渲染。"""

    def compose(self):
        yield BrandBar(id="brand-bar")

        with Horizontal():
            # Sidebar
            with Vertical(id="sidebar"):
                yield Label("导航", id="sidebar-label")
                nav_items = []
                for icon_name, key in self._nav_items:
                    li = ListItem(Label(icon_name, markup=False))
                    li.nav_key = key
                    nav_items.append(li)
                yield ListView(*nav_items, id="nav-list")

                # Status mini-panel
                yield Static("", id="status-mini")
                # 侧栏底部：只放两个真能用上的提示，不做装饰
                yield Label("? 快捷键   /help 命令", id="sidebar-hint")

            # Main area
            with Vertical(id="main-area"):
                # Chat view (default)
                with Vertical(id="view-chat"):
                    yield VerticalScroll(id="chat-output")

                    # 实时命令建议面板 (输入 / 时显示)
                    yield Vertical(id="cmd-hints")

                    with Vertical(id="prompt-box"), Horizontal(id="prompt-row"):
                        yield Label(">", id="prompt-caret")
                        yield Input(
                            placeholder="问点什么，或者 /help 看全部命令",
                            id="chat-input",
                        )
                    yield Static("", id="hint-line")

                # Dashboard view
                with Vertical(id="view-dashboard", classes="hidden"):
                    yield Label("系统仪表板", classes="tool-section-title")
                    with Horizontal():
                        yield Static("", id="dash-system")
                        yield Static("", id="dash-memory")
                    yield Label("最近任务", classes="tool-section-title")
                    yield DataTable(id="dash-tasks-table")

                # Tools view
                with Vertical(id="view-tools", classes="hidden"):
                    yield Label(" Butler 工具箱", classes="tool-section-title")
                    yield Tabs(
                        Tab("网络", id="tools-network"),
                        Tab("安全", id="tools-security"),
                        Tab("文档", id="tools-doc"),
                        Tab("系统", id="tools-system"),
                        Tab("技能", id="tools-skills"),
                    )
                    yield VerticalScroll(id="tools-content")

                # Memory view
                with Vertical(id="view-memory", classes="hidden"):
                    yield Label(" Butler 记忆库", classes="tool-section-title")
                    yield Tabs(
                        Tab("备忘录", id="memos-tab"),
                        Tab("长期记忆", id="long-mem-tab"),
                        Tab("最近对话", id="recent-tab"),
                    )
                    yield VerticalScroll(id="memory-content")

                # Tasks view
                with Vertical(id="view-tasks", classes="hidden"):
                    yield Label("任务看板", classes="tool-section-title")
                    with Horizontal():
                        yield Button("➕ 新建任务", id="btn-new-task", variant="primary")
                        yield Button("刷新", id="btn-refresh-tasks")
                    yield DataTable(id="tasks-table")

                # Skills view
                with Vertical(id="view-skills", classes="hidden"):
                    yield Label("技能管理", classes="tool-section-title")
                    with Horizontal():
                        yield Button("刷新技能", id="btn-refresh-skills")
                        yield Input(placeholder="搜索技能...", id="skill-search")
                    yield Tabs(
                        Tab("可调用技能", id="skills-tab-user"),
                        Tab(" Agent 技能", id="skills-tab-agent"),
                    )
                    yield Tree("可调用技能", id="skills-tree-user")
                    yield Tree("Agent 技能", id="skills-tree-agent", classes="hidden")
                    with Horizontal(id="skill-action-bar"):
                        yield Button("▶ 运行", id="btn-skill-run", variant="success")
                        yield Button("查看指令", id="btn-skill-view", variant="primary")
                        yield Button("详情", id="btn-skill-info", variant="default")
                        yield Label("", id="skill-selected-label")

                # Tools view (辅助工具)
                with Vertical(id="view-tools2", classes="hidden"):
                    yield Label("辅助工具", classes="tool-section-title")
                    with Horizontal():
                        yield Button("刷新工具", id="btn-refresh-tool-list")
                        yield Select([], id="tool-filter", allow_blank=True, prompt="筛选权限...")
                    yield DataTable(id="tools-table")
                    with Horizontal(id="tool-action-bar"):
                        yield Button("▶ 执行", id="btn-tool-run", variant="success")
                        yield Button("详情", id="btn-tool-info", variant="default")
                        yield Label("", id="tool-selected-label")

                # Packages view
                with Vertical(id="view-packages", classes="hidden"):
                    yield Label("包管理", classes="tool-section-title")
                    with Horizontal():
                        yield Button("列出包", id="btn-list-pkgs")
                        yield Input(placeholder="包路径 (安装用)", id="pkg-path")
                        yield Button("安装", id="btn-install-pkg", variant="primary")
                    yield DataTable(id="pkgs-table")

                # Agents view
                with Vertical(id="view-agents", classes="hidden"):
                    yield Label("数字员工管理", classes="tool-section-title")
                    with Horizontal():
                        yield Button("刷新员工", id="btn-refresh-agents")
                    yield Tree("员工列表", id="agents-tree")
                    with Horizontal():
                        yield Input(placeholder="员工角色", id="agent-role")
                        yield Input(placeholder="委派任务描述", id="agent-task")
                        yield Button("▶ 执行任务", id="btn-run-agent", variant="primary")

                # Reader view
                yield ReaderPanel(id="view-reader", classes="hidden")

                # Scan view
                yield ScanPanel(id="view-scan", classes="hidden")

                # TimeMachine view
                with Vertical(id="view-timemachine", classes="hidden"):
                    yield Label("⏰ 时光机", classes="tool-section-title")
                    with Horizontal():
                        yield Button("刷新快照", id="btn-refresh-tm")
                        yield Select([], id="tm-category")
                    yield DataTable(id="tm-table")

                # 底部提示行：对话里提示命令，其它视图里提示怎么回来
                yield Static("", id="hint-line")

                # Settings view
                with Vertical(id="view-settings", classes="hidden"):
                    yield Label(" Butler 设置", classes="tool-section-title")
                    yield Tabs(
                        Tab("主题", id="tab-theme"),
                        Tab(" API 配置", id="tab-api"),
                        Tab("语音", id="tab-voice"),
                        Tab("存储", id="tab-storage"),
                    )
                    yield VerticalScroll(id="settings-content")

        # 底部状态行：状态点 / 命令数 / 最近耗时 / 耗时曲线 / 内存 / 快捷键
        yield StatusLine(self.stats)

    def _set_view(self, view_key: str):
        self.current_view = view_key
        with contextlib.suppress(Exception):
            self.stats.view = next(
                (label for label, key in self._nav_items if key == view_key), view_key
            )
        for view_id in [
            "view-chat",
            "view-dashboard",
            "view-tools",
            "view-memory",
            "view-tasks",
            "view-skills",
            "view-tools2",
            "view-packages",
            "view-agents",
            "view-reader",
            "view-scan",
            "view-timemachine",
            "view-settings",
        ]:
            v = self.query_one(f"#{view_id}")
            if v:
                if view_id == f"view-{view_key}":
                    v.remove_class("hidden")
                else:
                    v.add_class("hidden")
        # Update nav highlight
        nav = self.query_one("#nav-list", ListView)
        if nav:
            children = list(nav.children)
            for i, (_, key) in enumerate(self._nav_items):
                if i < len(children):
                    li = children[i]
                    if key == view_key:
                        li.add_class("active")
                    else:
                        li.remove_class("active")
        self._refresh_hint_line(view_key)
        # 切视图时把焦点交给能用键盘操作的主控件：输入框在别的视图里是隐藏的，
        # 焦点要不悬空，回到对话时也得还给输入框，否则打字没反应。
        with contextlib.suppress(Exception):
            if view_key == "settings":
                self.query_one("#view-settings Tabs", Tabs).focus()
            elif view_key == "reader":
                self.query_one("#reader-rate").focus()
            elif view_key == "chat":
                self.query_one("#chat-input", Input).focus()

    def _append_chat(self, text: str, tag: str = "normal"):
        """一条消息 = 一个前缀符号 + 正文；工具输出的续行缩进两列。

        符号沿用 Claude Code 那套：用户 `>`、助手/工具 `⏺`、工具结果 `⎿`。
        不写「你」「Butler」这种自报家门的字，符号已经说明是谁在说话。
        """
        color = {
            "user": MIST_DARK["muted"],
            "ai": MIST_DARK["foreground"],
            "system": MIST_DARK["muted"],
            "error": MIST_DARK["error"],
            "ok": MIST_DARK["foreground"],
            "normal": MIST_DARK["foreground"],
        }.get(tag, MIST_DARK["foreground"])

        output = self.query_one("#chat-output", VerticalScroll)
        if not output:
            return

        mark, mark_color = message_prefix(tag)
        body_text = strip_emoji(text)
        # 工具结果整体缩进两列，挂在 └ 下面
        if tag == "system":
            body_text = indent_block(body_text, 2)
        # 一行撑满就不叫终端界面了：按可用宽度截断，中文按两列算
        avail = max(20, (output.size.width or self.size.width or 100) - 6)
        body_text = "\n".join(clip_line(line, avail) for line in body_text.split("\n"))

        try:
            body = Text.from_markup(theme_markup(body_text))
            body.stylize(color)
            line = Text()
            line.append(f"{mark} ", style=f"bold {MIST_DARK[mark_color]}")
            line.append_text(body)
            label = Label(line)
            output.mount(label)
        except Exception:
            label = Label(f"{mark} {body_text}")
            output.mount(label)
        with contextlib.suppress(Exception):
            output.scroll_end(animate=False)

    def _mount_tool_buttons(self, content, tab_id: str):
        """为当前工具分类挂载快捷执行按钮."""
        from textual.containers import Horizontal
        from textual.widgets import Button

        if tab_id == "tools-network":
            content.mount(Label("快速操作:"))
            content.mount(
                Horizontal(
                    Button("爬取网页", id="tool-crawl-url", variant="primary"),
                    Button("发邮件", id="tool-email-send", variant="success"),
                    Button("天气", id="tool-weather", variant="warning"),
                )
            )
            content.mount(
                Horizontal(
                    Button("翻译", id="tool-translate", variant="primary"),
                    Button("搜图", id="tool-img-search", variant="success"),
                )
            )

        elif tab_id == "tools-security":
            content.mount(
                Horizontal(
                    Button("加密文件", id="tool-encrypt", variant="primary"),
                    Button("解密文件", id="tool-decrypt", variant="warning"),
                    Button("安全审计", id="tool-audit-security", variant="error"),
                )
            )

        elif tab_id == "tools-doc":
            content.mount(
                Horizontal(
                    Button("格式转换", id="tool-convert", variant="primary"),
                    Button("文件管理", id="tool-file-mgr", variant="success"),
                )
            )

        elif tab_id == "tools-system":
            content.mount(
                Horizontal(
                    Button("系统监控", id="tool-monitor", variant="primary"),
                    Button("依赖管理", id="tool-dependency", variant="success"),
                    Button("系统诊断", id="tool-doctor", variant="warning"),
                    Button("技能列表", id="tool-skills-list", variant="default"),
                )
            )

        elif tab_id == "tools-skills":
            content.mount(Label("快速操作:"))
            content.mount(
                Horizontal(
                    Button("转 Markdown", id="skill-btn-markitdown", variant="primary"),
                    Button("读 Word", id="skill-btn-docx-read", variant="success"),
                    Button("✍ 建 Word", id="skill-btn-docx-create", variant="success"),
                )
            )
            content.mount(
                Horizontal(
                    Button("提取 PDF", id="skill-btn-pdf-extract", variant="primary"),
                    Button("合并 PDF", id="skill-btn-pdf-merge", variant="primary"),
                    Button("✂ 拆分 PDF", id="skill-btn-pdf-split", variant="primary"),
                )
            )
            content.mount(
                Horizontal(
                    Button("格式转换", id="skill-btn-format-convert", variant="success"),
                )
            )
            content.mount(Label("压缩归档:"))
            content.mount(
                Horizontal(
                    Button("压缩", id="skill-btn-archive-compress", variant="primary"),
                    Button("解压", id="skill-btn-archive-extract", variant="success"),
                    Button("列出内容", id="skill-btn-archive-list", variant="default"),
                )
            )
            content.mount(Label("系统管理:"))
            content.mount(
                Horizontal(
                    Button("软件列表", id="skill-btn-uninstaller", variant="warning"),
                    Button("残留扫描", id="skill-btn-uninstall-scan", variant="warning"),
                    Button("深度卸载", id="skill-btn-uninstall-do", variant="error"),
                )
            )
            content.mount(
                Horizontal(
                    Button("垃圾扫描", id="skill-btn-junk-scan", variant="warning"),
                    Button("垃圾清理", id="skill-btn-junk-clean", variant="error"),
                    Button("系统信息", id="skill-btn-sys-info", variant="primary"),
                )
            )
            content.mount(
                Horizontal(
                    Button(" Top进程", id="skill-btn-top-procs", variant="primary"),
                    Button("媒体扫描", id="skill-btn-media-scan", variant="success"),
                )
            )
            content.mount(Label("安装追踪 (3步):"))
            content.mount(
                Horizontal(
                    Button("1⃣ 安装前快照", id="skill-btn-track-start", variant="default"),
                    Button("2⃣ 安装后差异", id="skill-btn-track-stop", variant="default"),
                    Button("3⃣ 执行清理", id="skill-btn-track-clean", variant="error"),
                )
            )
            content.mount(Label("云盘操作:"))
            content.mount(
                Horizontal(
                    Button("云盘列表", id="skill-btn-storage-hub", variant="primary"),
                    Button("列出文件", id="skill-btn-cloud-list", variant="primary"),
                    Button("搜索文件", id="skill-btn-cloud-search", variant="success"),
                )
            )
            content.mount(
                Horizontal(
                    Button("传输状态", id="skill-btn-cloud-status", variant="default"),
                    Button("查找重复", id="skill-btn-cloud-dup", variant="default"),
                )
            )
            content.mount(Label("剪贴板服务:"))
            content.mount(
                Horizontal(
                    Button("▶ 启动", id="skill-btn-clip-magic", variant="success"),
                    Button("⏹ 停止", id="skill-btn-clip-stop", variant="error"),
                    Button("状态", id="skill-btn-clip-status", variant="primary"),
                    Button("历史", id="skill-btn-clip-history", variant="default"),
                )
            )
            content.mount(Label("安全测试:"))
            content.mount(
                Horizontal(
                    Button("端口扫描", id="skill-btn-sec-scan", variant="error"),
                    Button(" Web 测试", id="skill-btn-web-sec", variant="error"),
                )
            )
            content.mount(Label("服务控制:"))
            content.mount(
                Horizontal(
                    Button("全部状态", id="skill-btn-all-status", variant="primary"),
                )
            )

    def _refresh_skills(self):
        tree_user = self.query_one("#skills-tree-user", Tree)
        tree_agent = self.query_one("#skills-tree-agent", Tree)
        if not tree_user or not tree_agent:
            return

        tree_user.reset("可调用技能 (用户可直接使用)")
        tree_agent.reset(" Agent 技能 (仅 AI 大模型可用)")
        tree_user.root.expand()
        tree_agent.root.expand()

        try:
            skills = self._discover_skills_local()
            user_count = 0
            agent_count = 0

            for skill_id in sorted(skills.keys()):
                path = skills[skill_id]
                meta = self._load_skill_meta_local(skill_id)
                has_py = meta.get("has_python", False)
                access_level = "user" if has_py else "agent"
                name = meta.get("name", skill_id)
                desc = meta.get("description", "无描述")
                version = meta.get("version", "?")

                if access_level == "user":
                    node = tree_user.root.add(f" {skill_id} v{version}", expand=False)
                    node.skill_id = skill_id
                    node.add(f"名称: {name}")
                    node.add(f"描述: {desc}")
                    actions = meta.get("actions", [])
                    if actions:
                        node.add(f"动作: {', '.join(actions)}")
                    node.add(f"路径: {path}")
                    user_count += 1
                else:
                    node = tree_agent.root.add(f" {skill_id} v{version}", expand=False)
                    node.skill_id = skill_id
                    node.add(f"名称: {name}")
                    node.add(f"描述: {desc}")
                    keywords = meta.get("keywords", [])
                    if keywords:
                        node.add(f"关键词: {', '.join(keywords)}")
                    node.add("纯指令集，无 Python 入口")
                    node.add(f"路径: {path}")
                    agent_count += 1

            tree_user.root.add(f"── 共 {user_count} 个可调用技能 ──")
            tree_agent.root.add(f"── 共 {agent_count} 个 Agent 技能 ──")

        except Exception as e:
            tree_user.root.add(f"(技能加载失败: {e})")
            tree_agent.root.add(f"(技能加载失败: {e})")

    # ------------------------ Settings tabs ------------------------ #

    SETTINGS_TABS = ("tab-theme", "tab-api", "tab-voice", "tab-storage")

    def _settings_tab_id(self) -> str:
        """当前激活的设置页签；拿不到就当第一个。"""
        try:
            active = self.query_one("#view-settings Tabs", Tabs).active
            if active in self.SETTINGS_TABS:
                return active
        except Exception:
            pass
        return "tab-theme"

    def _build_theme_settings_lines(self) -> list[str]:
        return [
            "[bold] 主题[/bold]",
            "当前: 默认深色（butler-claude）",
            "可选: dark, light, google, apple",
        ]

    def _build_api_settings_lines(self) -> list[str]:
        # 动态读取当前 AI 提供商配置
        try:
            import os as _os

            from butler.core.config_model import PROVIDER_DEFAULTS

            _provider = _os.getenv("AI_PROVIDER", "deepseek") or "deepseek"
            _defaults = PROVIDER_DEFAULTS.get(_provider, PROVIDER_DEFAULTS["deepseek"])
            _label = _os.getenv("CUSTOM_PROVIDER_NAME", "") or ""
            _key_env = _defaults["key_env"]
            _kv = _os.getenv(_key_env, "") or ""
            _key_status = f"{_kv[:4]}***（已配置）" if _kv and "YOUR_" not in _kv else "未配置"
            _name = _defaults["display_name"] + (f"（{_label}）" if _label else "")
            return [
                "[bold] API 配置[/bold]",
                f"当前提供商: {_provider} ({_name})",
                f"密钥状态: {_key_env} = {_key_status}",
                "配置文件: config/config.yaml",
                "环境变量: .env",
                "  [提示] 在终端运行 [bold]butler config[/bold] 可交互式切换服务商/填写密钥",
                "运行 [bold]butler config show[/bold] 查看当前配置",
            ]
        except Exception:
            return [
                "[bold] API 配置[/bold]",
                "配置文件: config/config.yaml",
                "环境变量: .env",
                "  [提示] 在终端运行 [bold]butler config[/bold] 配置 AI 服务商",
            ]

    def _build_voice_settings_lines(self) -> list[str]:
        try:
            from package.core_utils.config_loader import config_loader

            mode = config_loader.get("voice.mode", "auto")
            backend = config_loader.get("reading.backend", "edge")
            narrator = config_loader.get("reading.narrator_voice", "zh-CN-XiaoxiaoNeural")
        except Exception:
            mode, backend, narrator = "auto", "edge", "zh-CN-XiaoxiaoNeural"
        return [
            "[bold] 语音[/bold]",
            f"语音引擎模式: {mode}",
            f"朗读后端: {backend} · 旁白音色: {narrator}",
            "语速（0.500x–2.000x，步进 0.005）：",
        ]

    def _build_storage_settings_lines(self) -> list[str]:
        return [
            "[bold] 存储[/bold]",
            "记忆后端: SQLite",
            "数据目录: data/butler_memory/",
        ]

    def _build_settings_html(self) -> str:
        """四个页签的纯文本合集（兼容旧调用方；界面按页签分开挂载）。"""
        lines = ["[bold] Butler 设置[/bold]\n"]
        lines.extend("\n".join(self._build_theme_settings_lines()).split("\n") + [""])
        lines.extend("\n".join(self._build_api_settings_lines()).split("\n") + [""])
        lines.extend("\n".join(self._build_voice_settings_lines()).split("\n") + [""])
        lines.extend("\n".join(self._build_storage_settings_lines()).split("\n") + [""])
        return "\n".join(lines)

    def _render_settings_tab(self, tab_id: str | None = None) -> None:
        """把设置页切到指定页签：清空内容区，只挂这一页的东西。

        语音页多挂一个进度条式语速滑块（#settings-rate）；其余页签是只读说明。
        """
        tab_id = tab_id if tab_id in self.SETTINGS_TABS else self._settings_tab_id()
        try:
            content = self.query_one("#settings-content", VerticalScroll)
        except Exception:
            return
        for child in list(content.children):
            child.remove()

        if tab_id == "tab-voice":
            from butler.core.reading.rate import load_default_rate

            content.mount(Label("\n".join(self._build_voice_settings_lines())))
            content.mount(RateSlider(load_default_rate(), id="settings-rate"))
            content.mount(
                Static(
                    "←/→ 0.005 · ↑/↓ 0.01 · PgUp/PgDn 0.05 · Home/End 两端 · 点/拖进度条定位 · 回车直接输入（三位小数）",
                    id="settings-rate-hint",
                )
            )
            content.mount(
                Static(
                    "改完立即生效并写回 config/config.yaml 的 reading.default_rate（只改这一行，注释保留）",
                    id="settings-rate-note",
                )
            )
            # 刚 mount 的控件要等这一帧刷新完才查得到，焦点稍后再给
            self.call_after_refresh(self._focus_speech_slider)
            return

        builders = {
            "tab-theme": self._build_theme_settings_lines,
            "tab-api": self._build_api_settings_lines,
            "tab-storage": self._build_storage_settings_lines,
        }
        builder = builders.get(tab_id, self._build_theme_settings_lines)
        content.mount(Label("\n".join(builder())))

    def _focus_speech_slider(self) -> None:
        """把键盘焦点交给当前屏上的语速条（设置页优先于朗读面板）。"""
        for selector in ("#settings-rate", "#reader-rate"):
            try:
                slider = self.query_one(selector, RateSlider)
            except Exception:
                continue
            with contextlib.suppress(Exception):
                if slider.display and slider.visible:
                    slider.focus()
                    return
