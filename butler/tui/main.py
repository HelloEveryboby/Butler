"""Butler TUI 主入口 - 启动完整的终端用户界面."""

import logging
import sys
import threading
import time
from pathlib import Path

# 确保项目根目录在 sys.path 中
project_root = Path(__file__).resolve().parent.parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

lib_path = project_root / "lib_external"
if lib_path.exists():
    import site

    site.addsitedir(str(lib_path))

import contextlib

from rich.text import Text
from textual.app import App
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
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

from butler.core.environment import run_preflight_check
from butler.core.event_bus import event_bus
from butler.tui.content_panels import ReaderPanel, ScanPanel
from butler.tui.design import (
    MIST_DARK,
    THEME_NAME,
    BrandBar,
    SessionStats,
    ShortcutsScreen,
    StatusLine,
    build_theme,
    clip_line,
    indent_block,
    message_prefix,
    strip_emoji,
    theme_markup,
    welcome_block,
)
from butler.tui.mixins.commands import CommandExecutionMixin
from butler.tui.mixins.events import EventHandlersMixin

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("ButlerTUI")


class ButlerTUI(EventHandlersMixin, CommandExecutionMixin, App):
    """Butler 完整终端用户界面."""

    CSS = """
    Screen {
        background: $panel;
        color: $text;
    }
    .hidden {
        display: none;
    }
    #sidebar {
        width: 24;
        background: $surface;
        border-right: solid $primary 50%;
        padding: 1 0;
    }
    #sidebar-hint {
        dock: bottom;
        height: 1;
        padding: 0 1;
        color: $text-disabled;
    }
    #sidebar-label {
        height: 2;
        padding: 0 1;
        color: $accent;
        text-style: bold;
    }
    #nav-list {
        height: 1fr;
        border: none;
        padding: 0 1;
    }
    #nav-list > ListItem {
        width: 1fr;
        padding: 0 1;
        color: $text-muted;
    }
    #nav-list > ListItem.--highlight {
        color: $text;
        background: $primary 22%;
    }
    #main-area {
        width: 1fr;
    }
    /* 侧栏保留控件只为内部导航状态（_set_view 还要高亮它），界面上不显示 */
    #sidebar {
        display: none;
    }
    Scrollbar {
        background: $surface;
        color: $primary 30%;
    }
    Scrollbar:hover {
        color: $primary 55%;
    }
    #chat-output {
        scrollbar-size-vertical: 1;
        height: 1fr;
        padding: 1 3;
        background: $background;
    }
    /* 输入区：一个圆角框，左边一个提示符，没有按钮 */
    #prompt-box {
        height: 3;
        margin: 0 3;
        border: round $primary 45%;
        background: $panel;
    }
    #prompt-row {
        height: 1;
    }
    #prompt-caret {
        width: 2;
        color: $primary;
        text-style: bold;
        content-align: center middle;
    }
    #chat-input {
        width: 1fr;
        height: 1;
        padding: 0;
        border: none;
        background: transparent;
    }
    /* 光标别用整块橙色盖住 placeholder 首字，改成下划线 */
    #chat-input > .input--cursor {
        background: transparent;
        color: $primary;
        text-style: underline;
    }
    #hint-line {
        height: 1;
        padding: 0 3;
        color: $text-disabled;
    }
    /* 各功能视图统一留白：标题不该顶着顶栏 */
    #view-dashboard,
    #view-tools,
    #view-tools2,
    #view-memory,
    #view-tasks,
    #view-skills,
    #view-packages,
    #view-agents,
    #view-reader,
    #view-scan,
    #view-timemachine,
    #view-settings {
        padding: 1 2;
    }
    #cmd-hints {
        height: auto;
        max-height: 10;
        padding: 0 1;
        background: $surface-darken-2;
        border-top: solid $accent 40%;
        display: none;
    }
    .hint-line {
        height: 1;
        padding: 0 1;
    }
    .hint-name {
        color: $accent;
        text-style: bold;
    }
    .hint-desc {
        color: $text-muted;
    }
    .hint-usage {
        color: $success;
    }
    .hint-line.hint-selected {
        background: $accent 30%;
        text-style: bold;
    }
    #status-bar {
        height: auto;
        padding: 0 1;
        background: $surface-darken-1;
        border-top: solid $primary 40%;
    }
    .nav-item {
        padding: 0 2;
    }
    .nav-item.active {
        background: $primary;
        color: $text;
    }
    .tool-section {
        padding: 1;
    }
    .tool-section-title {
        color: $accent;
        text-style: bold;
        padding: 0 1;
    }
    .tool-row {
        height: auto;
        padding: 0 1;
    }
    .tool-label {
        width: 15;
    }
    .tool-input {
        width: 1fr;
    }
    .execute-btn {
        width: 12;
    }
    .status-ok {
        color: $success;
    }
    .status-warn {
        color: $warning;
    }
    .status-err {
        color: $error;
    }
    """

    # Reactive state
    current_view = reactive("chat")
    status_message = reactive("就绪")

    BINDINGS = [
        ("question_mark", "shortcuts", "快捷键"),
        ("f1", "shortcuts", "快捷键"),
        ("ctrl+l", "clear_chat", "清空对话"),
        ("escape", "back_to_chat", "返回对话"),
    ]

    def __init__(self):
        super().__init__()
        self.stats = SessionStats()
        self.butler = None
        self.command_callback = None
        self._msg_queue = []
        self._queue_lock = threading.Lock()
        self._stop_event = threading.Event()
        # 实时命令建议状态
        self._hint_results: list = []
        self._hint_index = -1
        self._nav_items = [
            ("对话", "chat"),
            ("仪表板", "dashboard"),
            ("工具箱", "tools"),
            ("记忆", "memory"),
            ("任务", "tasks"),
            ("技能", "skills"),
            ("辅助工具", "tools2"),
            ("包管理", "packages"),
            ("员工", "agents"),
            ("朗读", "reader"),
            ("扫描", "scan"),
            ("时光机", "timemachine"),
            ("设置", "settings"),
        ]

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

    def on_mount(self):
        # 主题必须在挂载时注册：CSS 变量、$primary 之类都跟着它走
        with contextlib.suppress(Exception):
            self.register_theme(build_theme())
            self.theme = THEME_NAME
        self.set_interval(0.05, self._drain_queue)
        self._update_status("初始化中...")
        self._set_view("chat")
        self._init_chat_output()
        self._init_tools_view()
        self._init_dashboard()
        self._init_memory_view()
        self._init_tasks_view()
        self._init_skills_view()
        self._init_tools2_view()
        self._init_packages_view()
        self._init_agents_view()
        self._init_timemachine_view()
        self._init_settings_view()
        # 默认把焦点放到聊天输入框：否则用户打开界面直接打字，
        # 字符会被侧边栏列表吃掉，看不到任何反应。
        with contextlib.suppress(Exception):
            self.query_one("#chat-input").focus()

        # 收尾：初始化完成就该回到「就绪」，否则状态行永远停在「初始化中」
        if self.status_message == "初始化中...":
            self._update_status("就绪")

    # ------------------------ View Management ------------------------ #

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

    def _refresh_hint_line(self, view_key: str | None = None) -> None:
        """底部提示行：在对话里提示命令，在别的视图里提示怎么回来。"""
        key = view_key or self.current_view
        label = next((name for name, k in self._nav_items if k == key), key)
        if key == "chat":
            text = "? 快捷键  ·  /help 命令  ·  /view 切视图  ·  esc 返回"
        else:
            text = f"视图 {label}  ·  esc 返回对话  ·  /view 切视图  ·  ? 快捷键"
        with contextlib.suppress(Exception):
            self.query_one("#hint-line", Static).update(text)

    # ------------------------ Chat ------------------------ #

    def _init_chat_output(self):
        """开场只放一块欢迎，不预先灌一堆帮助——想看帮助的人会自己敲 /help。"""
        output = self.query_one("#chat-output", VerticalScroll)
        if output:
            output.mount(Static(welcome_block()))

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

    def _render_hints(self):
        """渲染命令建议列表到 #cmd-hints 面板."""
        panel = self.query_one("#cmd-hints", Vertical)
        if not panel:
            return
        # 清除旧条目
        for child in list(panel.children):
            child.remove()
        # 挂载新条目
        lines = []
        for i, cmd in enumerate(self._hint_results):
            selected = i == self._hint_index
            marker = "▶ " if selected else "  "
            lines.append(
                Static(
                    f"{marker}[bold]/{cmd.name:<14}[/bold] [dim]{cmd.description}[/dim]  [green]{cmd.usage}[/green]",
                    classes="hint-line" + (" hint-selected" if selected else ""),
                )
            )
        if lines:
            panel.mount(*lines)
        panel.display = True

    def _hide_hints(self):
        """隐藏命令建议面板."""
        panel = self.query_one("#cmd-hints", Vertical)
        if panel:
            panel.display = False
            for child in list(panel.children):
                child.remove()
        self._hint_results = []
        self._hint_index = -1

    def _apply_hint(self, cmd):
        """应用选中的建议，填入输入框."""
        inp = self.query_one("#chat-input", Input)
        if inp:
            inp.value = f"/{cmd.name} "
            inp.focus()
            with contextlib.suppress(Exception):
                inp.cursor_position = len(inp.value)
        self._hide_hints()

    def on_key(self, event):
        """键盘导航: Up/Down 选择, Tab 应用, Esc 关闭."""
        panel = self.query_one("#cmd-hints", Vertical)
        if not panel or not panel.display or not self._hint_results:
            return
        if event.key == "up":
            self._hint_index = (self._hint_index - 1) % len(self._hint_results)
            self._render_hints()
            event.stop()
        elif event.key == "down":
            self._hint_index = (self._hint_index + 1) % len(self._hint_results)
            self._render_hints()
            event.stop()
        elif event.key == "tab":
            if 0 <= self._hint_index < len(self._hint_results):
                self._apply_hint(self._hint_results[self._hint_index])
                event.stop()
        elif event.key == "escape":
            self._hide_hints()
            event.stop()

    def _handle_chat_input(self, text: str):
        started = time.monotonic()
        try:
            self._handle_chat_input_inner(text)
        finally:
            # 真实耗时：命令跑多久就记多久，状态行的 sparkline 才有意义
            self.stats.record(time.monotonic() - started)
            with contextlib.suppress(Exception):
                self.query_one("StatusLine").refresh()

    def _handle_chat_input_inner(self, text: str):
        self._append_chat(text, "user")

        # Check if we have a pending tool waiting for input
        pending = self._pending_tool
        if pending:
            self._pending_tool = None
            self._update_status("就绪")
            preset = getattr(self, "_pending_tool_params", None) or {}
            # 用 Linux 解析器处理带选项的输入, 退化为简单位置参数
            params = self._parse_pending_input(pending, text, preset)
            self._pending_tool_params = {}
            self._execute_tool(pending, params)
            return

        # 「/」前缀先走命令目录：/help /status 这些元命令如果落到 Linux 解析器，
        # 会被当成不存在的路径，回车只得到一句「未知工具: help」——界面提示和真实行为对不上。
        if text.startswith("/"):
            from butler.tui.command_catalog import _BY_NAME as _CATALOG

            head = text[1:].split(None, 1)[0].lower() if text[1:].strip() else ""
            if head in _CATALOG:
                if self._try_tool_command(text):
                    return
                self._handle_slash_command(text)
                return
            # 不是目录里的命令，但确实是本机可执行文件/目录时才交给 Linux 解析
            if head and Path(text.split(None, 1)[0]).exists() and self._try_linux_command(text):
                return
            self._handle_slash_command(text)
            return

        # 尝试 Linux 风格命令 (无 / 前缀, 支持 -f --flag | >)
        if self._try_linux_command(text):
            return

        # Send to Butler if available
        if self.command_callback:
            try:
                self.command_callback("text", text)
            except Exception as e:
                self._append_chat(f"错误: {e}", "error")
        else:
            # Demo mode: simulate response
            self._simulate_butler_response(text)

    # ── 命令名 → tool_name 映射 ──
    _CMD_TO_TOOL = {
        # 技能命令
        "markitdown": ("skill_markitdown", {}),
        "docx_read": ("skill_docx", {"action": "read"}),
        "docx_create": ("skill_docx", {"action": "create"}),
        "pdf_extract": ("skill_pdf", {"action": "extract_text"}),
        "pdf_merge": ("skill_pdf", {"action": "merge"}),
        "pdf_split": ("skill_pdf", {"action": "split"}),
        "archive_compress": ("skill_archive", {"action": "compress"}),
        "archive_extract": ("skill_archive", {"action": "extract"}),
        "archive_list": ("skill_archive", {"action": "list_contents"}),
        "archive_preview": ("skill_archive", {"action": "preview"}),
        "uninstaller": ("skill_uninstaller", {}),
        "uninstall_scan": ("skill_uninstall_scan", {}),
        "uninstall_do": ("skill_uninstall_do", {}),
        "junk_scan": ("skill_junk_scan", {}),
        "junk_clean": ("skill_junk_clean", {}),
        "sys_info": ("skill_sys_info", {}),
        "top_procs": ("skill_top_procs", {}),
        "media_scan": ("skill_media_scan", {}),
        "storage_hub": ("skill_storage_hub", {}),
        "cloud_list": ("skill_cloud_list", {}),
        "cloud_search": ("skill_cloud_search", {}),
        "cloud_transfer": ("skill_cloud_transfer", {}),
        "cloud_status": ("skill_cloud_status", {}),
        "cloud_duplicates": ("skill_cloud_duplicates", {}),
        "clip_magic": ("skill_clip_magic", {}),
        "clip_history": ("skill_clip_history", {}),
        "skill_stop": ("skill_stop", {}),
        "skill_status": ("skill_status", {}),
        "sec_scan": ("skill_sec_scan", {}),
        "web_sec_test": ("skill_web_sec_test", {}),
        "format_convert": ("skill_format_convert", {}),
        "track_start": ("skill_track_start", {}),
        "track_stop": ("skill_track_stop", {}),
        "track_clean": ("skill_track_clean", {}),
        # 网络命令
        "weather": ("weather", {}),
        "crawl_url": ("crawl_url", {}),
        "crawl_query": ("crawl_query", {}),
        "email_send": ("email_send", {}),
        "email_recv": ("email_recv", {}),
        "img_search": ("img_search", {}),
        "translate": ("translate", {}),
        "translate_file": ("translate_file", {}),
        "translate_url": ("translate_url", {}),
        # 安全命令
        "encrypt": ("encrypt", {}),
        "decrypt": ("decrypt", {}),
        "audit_security": ("audit_security", {}),
        "audit_dir": ("audit_dir", {}),
        # 文档命令
        "convert": ("convert", {}),
        "file_create": ("file_create", {}),
        "file_read": ("file_read", {}),
        "file_delete": ("file_delete", {}),
        "file_list": ("file_list", {}),
        # 系统命令
        "monitor": ("monitor", {}),
        "dep_install": ("dep_install", {}),
        "dep_all": ("dep_all", {}),
        "doctor": ("doctor", {}),
        "skills_list": ("skills_list", {}),
        # 对话/管理命令
        "help": ("help", {}),
        "commands": ("commands", {}),
        "howto": ("howto", {}),
        "status": ("status", {}),
        "kairos": ("kairos", {}),
        "performance": ("performance", {}),
        "dream": ("dream", {}),
        "focus": ("focus", {}),
        "focus-stop": ("focus-stop", {}),
        "clear": ("clear", {}),
        "tasks": ("tasks", {}),
        "team": ("team", {}),
        "memory": ("memory", {}),
        "profile": ("profile", {}),
        "exit": ("exit", {}),
        # 底层执行命令
        "py": ("py", {}),
        "sh": ("sh", {}),
        "py_eval": ("py_eval", {}),
    }

    def _slash_views(self, arg: str = "") -> None:
        """`/view` 列视图、`/view 3` 或 `/view 记忆` 切过去。

        侧栏收进命令之后，这一条是「我还能去哪」的唯一入口，
        所以列表要把序号一起印出来——打字比方向键快。
        """
        arg = (arg or "").strip().lower()
        if not arg:
            lines = ["视图 (用 /view <序号|名字> 切换，esc 回到对话):"]
            for index, (label, key) in enumerate(self._nav_items, start=1):
                mark = "›" if key == self.current_view else " "
                lines.append(f"  {mark} {index:>2}. {label:<6} /view {key}")
            self._append_chat("\n".join(lines), "system")
            return

        target = None
        if arg.isdigit():
            index = int(arg)
            if 1 <= index <= len(self._nav_items):
                target = self._nav_items[index - 1][1]
        else:
            for label, key in self._nav_items:
                if arg in (key, label.lower()):
                    target = key
                    break
        if not target:
            self._append_chat(f"没有这个视图: {arg}（敲 /view 看全部）", "error")
            return
        label = next(name for name, key in self._nav_items if key == target)
        self._set_view(target)
        self._append_chat(f"→ {label}（esc 回到对话）", "system")

    def _handle_slash_command(self, cmd: str):
        parts = cmd[1:].split(None, 1)
        if not parts:
            return
        name = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        from butler.tui.command_catalog import (
            find_by_intent,
            format_command_help,
            format_command_overview,
            get_command,
            suggest_for_unknown,
        )

        # ── 视图切换：界面上没有侧栏了，13 个视图靠命令进 ──
        if name in ("view", "views", "视图", "切屏"):
            self._slash_views(arg)
            return

        # ── 特殊元命令 (不注册在目录里) ──
        if name in ("help", "h", "?", "帮助", "bz"):
            if arg:
                # /help <命令名> → 详细帮助
                entry = get_command(arg)
                if entry:
                    self._append_chat(format_command_help(entry), "system")
                else:
                    # 模糊搜索
                    suggestions = suggest_for_unknown(arg)
                    if suggestions:
                        lines = [f"未找到命令 '{arg}'，相似命令:"]
                        for s in suggestions:
                            lines.append(f"  /{s.name}  —  {s.description}")
                        lines.append("\n输入 /help <命令名> 查看详细用法")
                        self._append_chat("\n".join(lines), "system")
                    else:
                        self._append_chat(
                            f"未找到命令 '{arg}'，输入 /commands 浏览所有命令", "error"
                        )
            else:
                self._append_chat(format_command_overview(), "system")
            return

        if name in ("commands", "cmd", "命令列表", "所有命令", "allcmd"):
            self._append_chat(format_command_overview(arg), "system")
            return

        if name in ("howto", "how", "怎么做", "如何", "怎么"):
            if not arg:
                self._append_chat(
                    "用法: /howto <你想做什么>\n示例: /howto 我想加密一个文件", "system"
                )
                return
            results = find_by_intent(arg, limit=3)
            if results:
                lines = [f"根据「{arg}」，推荐以下命令:"]
                for cmd_entry, score in results:
                    stars = "" * max(1, int(score * 5))
                    lines.append(
                        f"  [cyan]/{cmd_entry.name}[/cyan]  {cmd_entry.description}  {stars}"
                    )
                    lines.append(f"用法: {cmd_entry.usage}")
                lines.append("\n输入 /help <命令名> 查看详细用法")
                self._append_chat("\n".join(lines), "system")
            else:
                self._append_chat(
                    f"没有找到匹配「{arg}」的命令，试试 /commands 浏览所有命令", "error"
                )
            return

        # ── 命令解释/翻译/对比 (转发给 Linux 风格处理器) ──
        if name in (
            "cmd_explain",
            "explain",
            "cmd_translate",
            "cmd_compare",
            "compare",
            "os_help",
            "oslist",
            "oscommands",
        ):
            # 去掉 / 前缀, 用 Linux 解析器统一处理 (支持 -c / -t / -l 等选项)
            reconstructed = cmd[1:]
            if self._try_linux_command(reconstructed):
                return

        # ── 在目录中查找命令 ──
        entry = get_command(name)
        if entry:
            self._dispatch_catalog_command(entry, arg)
        else:
            # 未知命令 → "你是想说?"建议
            suggestions = suggest_for_unknown(name)
            if suggestions:
                lines = [f"未知命令: /{name}"]
                lines.append("你是想说?")
                for s in suggestions:
                    lines.append(f"  [cyan]/{s.name}[/cyan]  —  {s.description}")
                lines.append("\n输入 /commands 浏览所有命令，或 /howto <描述> 按意图搜索")
                self._append_chat("\n".join(lines), "error")
            else:
                self._append_chat(
                    f"未知命令: /{name}\n输入 /help 查看命令列表，/commands 浏览分类，或 /howto <你想做什么> 按意图搜索",
                    "error",
                )

    def _simulate_butler_response(self, text: str):
        self._append_chat(
            f"[演示模式] Butler 收到: '{text}'。\n启动完整 Butler 运行时后将启用真实 AI 对话能力。",
            "ai",
        )

    def _show_status(self):
        status = (
            " Butler 系统状态:\n"
            f"  - UI 模式: TUI (终端)\n"
            f"  - 运行时: {'已连接' if self.butler else '未连接'}\n"
            f"  - 当前视图: {self.current_view}\n"
        )
        self._append_chat(status, "system")

    def _show_kairos(self):
        msg = " KAIROS 状态 (需要完整运行时):\n  - 性能模式: NORMAL\n  - 电池: --\n  - 节流: --\n  - 协作队友: --"
        self._append_chat(msg, "system")

    # ------------------------ Tools View ------------------------ #

    _current_tools_tab = "tools-network"

    def _init_tools_view(self):
        self._update_tools_content("tools-network")

    def _update_tools_content(self, tab_id: str):
        self._current_tools_tab = tab_id
        content = self.query_one("#tools-content", VerticalScroll)
        if not content:
            return
        for child in list(content.children):
            child.remove()

        form_html = self._build_tools_form(tab_id)
        content.mount(Label(form_html))

        # Add interactive buttons for the active tab
        self._mount_tool_buttons(content, tab_id)

    _TOOL_FORM_TEXTS = {
        "tools-network": (
            "[bold cyan]网络工具[/bold cyan]\n\n"
            "[bold]爬虫:[/bold]\n"
            "  URL输入爬取:  /crawl_url <url>\n"
            "关键词搜索爬取:  /crawl_query <keyword>\n\n"
            "[bold]邮件:[/bold]\n"
            "发送邮件:  /email_send <to> <subject> <body>\n"
            "接收邮件:  /email_recv\n\n"
            "[bold]图片搜索:[/bold]\n"
            "关键词搜图:  /img_search <keyword>\n"
            "本地图片识别:  /img_local <path>\n\n"
            "[bold]天气:[/bold]\n"
            "查询天气:  /weather <city>\n\n"
            "[bold]翻译:[/bold]\n"
            "翻译文本:  /translate <text>\n"
            "翻译文件:  /translate_file <path>\n"
            "翻译网页:  /translate_url <url>\n"
        ),
        "tools-security": (
            "[bold yellow] 安全工具[/bold yellow]\n\n"
            "[bold]文件加密:[/bold]\n"
            "  AES加密:  /encrypt <path>\n"
            "  AES解密:  /decrypt <path>\n\n"
            "[bold]安全审计:[/bold]\n"
            "全面安全审计:  /audit_security\n"
            "目录审计:  /audit_dir <path>\n"
        ),
        "tools-doc": (
            "[bold green] 文档工具[/bold green]\n\n"
            "[bold]格式转换:[/bold]\n"
            "文件转换:  /convert <input> <output>\n\n"
            "[bold]文件管理:[/bold]\n"
            "创建文件:  /file_create <path> [content]\n"
            "读取文件:  /file_read <path>\n"
            "删除文件:  /file_delete <path>\n"
            "列出目录:  /file_list <path>\n"
        ),
        "tools-system": (
            "[bold magenta] 系统工具[/bold magenta]\n\n"
            "[bold]系统监控:[/bold]\n"
            "运行监控:  /monitor\n\n"
            "[bold]依赖管理:[/bold]\n"
            "安装依赖:  /dep_install [package]\n"
            "全量安装:  /dep_all\n\n"
            "[bold]系统诊断:[/bold]\n"
            "一键诊断:  /doctor\n\n"
            "[bold]技能管理:[/bold]\n"
            "列出技能:  /skills_list\n"
            "查找技能:  /skills_find <keyword>\n"
        ),
        "tools-skills": (
            "[bold cyan]技能工具箱 (Linux 风格, 无需 AI)[/bold cyan]\n\n"
            "[bold]文档处理:[/bold]\n"
            "  markitdown -i <文件> [-o <输出>]\n"
            "  docx_read -i <文件>\n"
            "  docx_create -o <路径> -t <标题> -c <内容>\n"
            "  pdf_extract -i <文件>\n"
            "  pdf_merge -i <文件1,文件2> -o <输出>\n"
            "  pdf_split -i <文件> [-o <目录>]\n"
            "  format_convert -i <输入> -f <docx|epub|png|html>\n\n"
            "[bold]压缩归档:[/bold]\n"
            "  archive_compress -o <输出> -t <目标> [-p <密码>]\n"
            "  archive_extract -i <压缩包> [-d <目录>] [-p <密码>]\n"
            "  archive_list -i <压缩包>\n"
            "  archive_preview -i <压缩包> -f <包内文件> [-p <密码>]\n\n"
            "[bold]系统管理:[/bold]\n"
            "  uninstaller [--action list|uninstall] [-n <软件名>]\n"
            "  uninstall_scan -n <软件名>\n"
            "  uninstall_do -n <软件名> [--no-dry-run]\n"
            "  junk_scan [--categories <类型>]\n"
            "  junk_clean [--no-dry-run]\n"
            "  sys_info\n"
            "  top_procs [-s cpu|memory] [-n <数量>]\n\n"
            "[bold]安装追踪 (3步流程):[/bold]\n"
            "  track_start    # 安装前快照\n"
            "  track_stop     # 安装后差异\n"
            "  track_clean    # 执行清理\n\n"
            "[bold]媒体与存储:[/bold]\n"
            "  media_scan\n"
            "  storage_hub [--action list]\n"
            "  cloud_list -d <云盘ID> [-p <路径>]\n"
            "  cloud_search -q <关键词>\n"
            "  cloud_transfer -s <源盘> -d <目标盘> -f <文件名>\n"
            "  cloud_status -t <任务ID>\n"
            "  cloud_duplicates\n\n"
            "[bold]剪贴板服务:[/bold]\n"
            "  clip_magic              # 启动\n"
            "  skill_stop -n clip_magic   # 停止\n"
            "  skill_status -n clip_magic # 状态\n"
            "  clip_history            # 历史\n\n"
            "[bold]安全测试:[/bold]\n"
            "  sec_scan -t <目标IP> [-p <端口>]\n"
            "  web_sec_test -t <URL> [-m recon|scan|full]\n\n"
            "[bold]管道与重定向:[/bold]\n"
            "  pdf_extract -i paper.pdf | grep keyword\n"
            "  sys_info > system_snapshot.txt\n"
            "  uninstaller | head 5\n\n"
            "[bold]帮助:[/bold]\n"
            "任意命令 --help 或 -h 查看用法\n\n"
            "[bold cyan]OS 原生命令 (跨平台)[/bold cyan]\n\n"
            "[bold]文件操作:[/bold]  ls cat cp mv rm mkdir touch pwd ln chmod\n"
            "[bold]搜索:[/bold]      find grep locate which whereis rg\n"
            "[bold]进程:[/bold]      ps top kill killall tasklist taskkill\n"
            "[bold]网络:[/bold]      ping ifconfig ipconfig netstat curl wget ssh nslookup\n"
            "[bold]系统:[/bold]      uname uptime free lscpu whoami env hostname date\n"
            "[bold]文本:[/bold]      echo sed awk sort uniq cut tr tee xargs jq wc diff\n"
            "[bold]包管理:[/bold]    apt brew pip winget\n"
            "[bold]压缩:[/bold]      tar zip unzip gzip\n"
            "[bold]macOS:[/bold]     open pbcopy pbpaste say defaults\n"
            "[bold]Windows:[/bold]   dir type copy move del systeminfo where findstr clip\n"
            "[bold]服务:[/bold]      systemctl crontab sudo nohup watch sleep\n\n"
            "[bold]OS 命令示例:[/bold]\n"
            "  ls -la /tmp\n"
            "  cat config.yaml | grep port\n"
            "  ping -c 4 8.8.8.8\n"
            "  ps aux | head 10\n"
            "  find / -name '*.py' 2>/dev/null | head 20\n"
            "  ls > files.txt\n"
            "  os_help                    # 列出所有支持的 OS 命令\n"
        ),
    }

    def _build_tools_form(self, tab_id: str) -> str:
        """按工具分类返回帮助文案；未分类的页签返回空串。"""
        return self._TOOL_FORM_TEXTS.get(tab_id, "")

        return ""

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

    # Tool button handlers

    # ── 技能按钮处理器 (无 AI 可用) ──

    # ── 子操作按钮 ──

    def _prompt_and_execute(self, tool_name: str, prompt: str):
        """在聊天区提示用户输入参数并执行工具."""
        self._append_chat(prompt, "system")
        self._pending_tool = tool_name
        self._update_status(f"等待输入: {prompt[:30]}...")

    @staticmethod
    def _capability_result_text(result) -> str:
        """把能力返回的 dict 转成聊天区可读文本。"""
        if isinstance(result, dict):
            if "error" in result:
                return f"❌ {result['error']}"
            return str(result.get("result", result))
        return str(result)

    @staticmethod
    def _format_archive_preview(result) -> str:
        """把 preview_archive 返回的 dict 格式化为聊天区可读的预览文本。"""
        if not isinstance(result, dict):
            return str(result)
        if result.get("error") or not result.get("success"):
            return f"❌ 预览失败: {result.get('error') or '未知错误'}"
        filename = result.get("filename", "?")
        size = result.get("size", 0)
        mime = result.get("mime", "")
        kind = result.get("kind", "binary")
        truncated = bool(result.get("truncated"))
        header = f"压缩包内预览: {filename}  ({size} 字节, {mime})"
        if kind == "text":
            content = result.get("content", "")
            display_limit = 6000
            shown = content[:display_limit]
            note = ""
            if len(content) > display_limit:
                note = (
                    f"\n...（聊天区仅显示前 {display_limit} 字符，完整内容请在压缩包浏览器中预览）"
                )
            elif truncated:
                note = "\n...（文件过大，已截断）"
            return f"{header}\n──────────\n{shown}{note}"
        extra = (
            "（已加载预览数据）" if result.get("data_base64") else "（文件过大，未附带预览数据）"
        )
        return f"{header}\n类型: {kind} {extra}\n提示: 在压缩包浏览器中双击该文件可用外部程序打开。"

    @property
    def _pending_tool(self):
        if not hasattr(self, "_pending_tool_value"):
            self._pending_tool_value = None
        return self._pending_tool_value

    @_pending_tool.setter
    def _pending_tool(self, value):
        self._pending_tool_value = value

    @property
    def _pending_tool_params(self):
        if not hasattr(self, "_pending_tool_params_value"):
            self._pending_tool_params_value = {}
        return self._pending_tool_params_value

    @_pending_tool_params.setter
    def _pending_tool_params(self, value):
        self._pending_tool_params_value = value

    # ------------------------ Dashboard ------------------------ #

    def _init_dashboard(self):
        self._update_dashboard()

    def _update_dashboard(self):
        sys_info = self._get_system_info()
        mem_info = self._get_memory_info()

        sys_static = self.query_one("#dash-system", Static)
        if sys_static:
            sys_static.update(sys_info)

        mem_static = self.query_one("#dash-memory", Static)
        if mem_static:
            mem_static.update(mem_info)

        tasks_table = self.query_one("#dash-tasks-table", DataTable)
        if tasks_table:
            tasks_table.clear(columns=True)
            tasks_table.add_columns("ID", "任务", "状态", "负责人")
            tasks = self._get_sample_tasks()
            for t in tasks[:5]:
                status_icon = {"pending": "⏳", "in_progress": "▶", "completed": "✅"}.get(
                    t["status"], "❓"
                )
                tasks_table.add_row(
                    str(t["id"]), t["subject"], f"{status_icon} {t['status']}", t.get("owner", "-")
                )

    def _get_system_info(self) -> str:
        try:
            import psutil

            cpu = psutil.cpu_percent(interval=0.5)
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("/")
            return (
                f"[bold]系统资源[/bold]\n"
                f"  CPU: {cpu}%\n"
                f"内存: {mem.percent}% ({mem.used // 1024 // 1024}MB / {mem.total // 1024 // 1024}MB)\n"
                f"磁盘: {disk.percent}% ({disk.free // 1024 // 1024 // 1024}GB 可用)\n"
            )
        except Exception:
            return "[bold]系统资源[/bold]\n  （需要 psutil 包）"

    def _get_memory_info(self) -> str:
        return (
            "[bold]Butler 记忆[/bold]\n"
            "后端: SQLite (本地)\n"
            "状态: 已连接\n"
            "长期记忆: 已激活\n"
            "做梦引擎: 就绪\n"
        )

    def _get_sample_tasks(self):
        try:
            from butler.core.task_manager import task_manager

            return task_manager.list_business_tasks()
        except Exception:
            return [
                {
                    "id": 1,
                    "subject": "示例任务: 配置 API 密钥",
                    "status": "pending",
                    "owner": "user",
                },
                {
                    "id": 2,
                    "subject": "示例任务: 检查系统健康",
                    "status": "in_progress",
                    "owner": "system",
                },
            ]

    # ------------------------ Memory View ------------------------ #

    def _init_memory_view(self):
        tabs = self.query_one("#view-memory", Vertical)
        if not tabs:
            return

        # Load default content for each tab
        self._update_memory_content("memos")

    def _update_memory_content(self, tab_id: str):
        content = self.query_one("#memory-content", VerticalScroll)
        if not content:
            return
        for child in list(content.children):
            child.remove()

        if tab_id == "memos":
            text = self._get_memos()
        elif tab_id == "long-mem":
            text = self._get_long_memory()
        elif tab_id == "recent":
            text = self._get_recent_history()
        else:
            text = "选择要查看的记忆类型"

        content.mount(Label(text))

    def _get_memos(self) -> str:
        try:
            return " Butler 备忘录\n\n（记忆引擎就绪后显示实际内容）"
        except Exception:
            return " Butler 备忘录\n\n（记忆模块加载中...）"

    def _get_long_memory(self) -> str:
        return "长期记忆库\n\n（显示已存储的事实与知识条目）"

    def _get_recent_history(self) -> str:
        return "最近对话历史\n\n（显示最近的交互记录）"

    # ------------------------ Tasks View ------------------------ #

    def _init_tasks_view(self):
        table = self.query_one("#tasks-table", DataTable)
        if table:
            table.add_columns("ID", "任务", "状态", "负责人", "操作")
            self._refresh_tasks()

    def _refresh_tasks(self):
        table = self.query_one("#tasks-table", DataTable)
        if not table:
            return
        table.clear()
        tasks = self._get_sample_tasks()
        for t in tasks:
            status_icon = {"pending": "⏳", "in_progress": "▶", "completed": "✅"}.get(
                t["status"], "❓"
            )
            table.add_row(
                str(t["id"]),
                t["subject"],
                f"{status_icon} {t['status']}",
                t.get("owner", "-"),
                "详情",
            )

    # ------------------------ Skills View ------------------------ #

    def _init_skills_view(self):
        self._refresh_skills()
        self._skill_current_tab = "user"
        self._skill_selected_id = None

    def _update_skill_action_bar(self):
        label = self.query_one("#skill-selected-label", Label)
        btn_run = self.query_one("#btn-skill-run", Button)
        btn_view = self.query_one("#btn-skill-view", Button)

        if not self._skill_selected_id:
            if label:
                label.update("")
            if btn_run:
                btn_run.disabled = True
            if btn_view:
                btn_view.disabled = True
            return

        skill_id, access_level = self._skill_selected_id
        if label:
            tag = "" if access_level == "user" else ""
            label.update(f"{tag} {skill_id}")
        if btn_run:
            btn_run.disabled = access_level != "user"
        if btn_view:
            btn_view.disabled = False

    def _discover_skills_local(self) -> dict:
        from butler.core.skill_registry import discover_skills

        return discover_skills()

    def _load_skill_meta_local(self, skill_id: str) -> dict:
        from butler.core.skill_registry import get_skill

        result = get_skill(skill_id)
        if result is None:
            return {}
        path, meta = result
        return meta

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

    # ------------------------ Tools View (辅助工具) ------------------------ #

    def _init_tools2_view(self):
        self._refresh_tools()
        self._tool_selected = None
        filter_select = self.query_one("#tool-filter", Select)
        if filter_select:
            filter_select.set_options(
                [
                    ("全部", ""),
                    ("自动执行", "always_allow"),
                    ("需确认", "require_confirm"),
                ]
            )

    def _refresh_tools(self):
        table = self.query_one("#tools-table", DataTable)
        if not table:
            return
        table.clear(columns=True)
        table.add_columns("工具名", "描述", "权限", "只读", "破坏性")

        try:
            from butler.core.tool_bridge import list_tools

            tools = list_tools()
            for t in tools:
                perm_icon = "" if t["permission_level"] == "always_allow" else ""
                ro = "" if t.get("is_read_only") else "✏"
                ds = "" if t.get("is_destructive") else ""
                table.add_row(
                    t["name"],
                    t["description"][:45],
                    f"{perm_icon} {t['permission_level']}",
                    ro,
                    ds,
                )
        except Exception as e:
            table.add_row("(工具加载失败)", str(e), "", "", "")

    # ------------------------ Packages View ------------------------ #

    def _init_packages_view(self):
        table = self.query_one("#pkgs-table", DataTable)
        if table:
            table.add_columns("名称", "版本", "状态", "类型")
        self._refresh_packages()

    def _refresh_packages(self):
        table = self.query_one("#pkgs-table", DataTable)
        if not table:
            return
        table.clear()

        try:
            from butler.package_runtime.loader import PackageLoader

            loader = PackageLoader()
            packages = loader.registry.list_packages()
            for p in packages:
                manifest = loader.get_manifest(p["name"])
                ptype = manifest.type if manifest else "unknown"
                table.add_row(p["name"], p["version"], p["status"], ptype)
        except Exception:
            table.add_row("(包列表加载中...)", "", "", "")

    # ------------------------ Agents View ------------------------ #

    def _init_agents_view(self):
        self._refresh_agents()

    def _refresh_agents(self):
        tree = self.query_one("#agents-tree", Tree)
        if not tree:
            return
        tree.root.add("正在加载员工列表...", expand=False)

        try:
            from butler.package_runtime.loader import PackageLoader

            loader = PackageLoader()
            packages = loader.registry.list_packages()
            for p in packages:
                manifest = loader.get_manifest(p["name"])
                if manifest and manifest.type == "agent":
                    tree.root.add(
                        f" {p['name']} v{p['version']}",
                        expand=False,
                    )
        except Exception as exc:
            logger.debug("构建包列表树失败: %s", exc)

        if not list(tree.root.children):
            tree.root.add("(暂无数字员工角色，请先安装 agent 类型的包)")

    # ------------------------ TimeMachine ------------------------ #

    def _init_timemachine_view(self):
        self._refresh_timemachine()

    def _refresh_timemachine(self):
        table = self.query_one("#tm-table", DataTable)
        if not table:
            return
        table.clear(columns=True)
        table.add_columns("时间", "类别", "详情")

        try:
            from butler.core.time_machine import time_machine

            now = time.time()
            snapshots = time_machine.get_range(now - 3600, now)
            for s in snapshots[-20:]:
                ts = s.get("timestamp", 0)
                import datetime

                dt = datetime.datetime.fromtimestamp(ts)
                cat = s.get("category", "unknown")
                payload = s.get("payload", {})
                detail = str(payload)[:100] if isinstance(payload, dict) else str(payload)[:100]
                table.add_row(dt.strftime("%H:%M:%S"), cat, detail)
        except Exception:
            table.add_row("(时光机数据加载中...)", "", "")

    # ------------------------ Settings View ------------------------ #

    def _init_settings_view(self):
        content = self.query_one("#settings-content", VerticalScroll)
        if not content:
            return
        settings_html = self._build_settings_html()
        content.mount(Label(settings_html))

    def _build_settings_html(self) -> str:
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
            _api_lines = [
                "[bold] API 配置[/bold]",
                f"当前提供商: {_provider} ({_name})",
                f"密钥状态: {_key_env} = {_key_status}",
                "配置文件: config/config.yaml",
                "环境变量: .env",
                "  [提示] 在终端运行 [bold]butler config[/bold] 可交互式切换服务商/填写密钥",
                "运行 [bold]butler config show[/bold] 查看当前配置\n",
            ]
        except Exception:
            _api_lines = [
                "[bold] API 配置[/bold]",
                "配置文件: config/config.yaml",
                "环境变量: .env",
                "  [提示] 在终端运行 [bold]butler config[/bold] 配置 AI 服务商\n",
            ]

        lines = [
            "[bold] Butler 设置[/bold]\n",
            "[bold] 主题[/bold]",
            "当前: 默认深色",
            "可选: dark, light, google, apple\n",
        ]
        lines.extend(_api_lines)
        lines.extend(
            [
                "[bold] 语音[/bold]",
                "模式: offline",
                "可选: offline, local, online\n",
                "[bold]存储[/bold]",
                "记忆后端: SQLite",
                "数据目录: data/butler_memory/\n",
            ]
        )
        return "\n".join(lines)

    # ------------------------ Tools (CLI commands) ------------------------ #

    # ------------------------ Status / Queue ------------------------ #

    def _update_status(self, msg: str):
        self.status_message = msg
        self.stats.status = msg

    def _drain_queue(self):
        with self._queue_lock:
            while self._msg_queue:
                try:
                    msg_type, payload = self._msg_queue.pop(0)
                    if msg_type == "chat":
                        self._append_chat(
                            str(payload.get("text", "")), payload.get("tag", "normal")
                        )
                    elif msg_type == "status":
                        self._update_status(str(payload))
                except Exception as exc:
                    logger.debug("处理 TUI 消息失败，跳过该条: %s", exc)

    def enqueue_message(self, msg_type: str, payload: dict):
        with self._queue_lock:
            self._msg_queue.append((msg_type, payload))

    def action_shortcuts(self) -> None:
        self.push_screen(ShortcutsScreen())

    def action_clear_chat(self) -> None:
        """ctrl+l：清掉消息流，重新放一块欢迎。Claude Code 也是这个键。"""
        output = self.query_one("#chat-output", VerticalScroll)
        if output:
            for child in list(output.children):
                child.remove()
        self._init_chat_output()

    def action_back_to_chat(self) -> None:
        """esc：从任意视图回到对话。已经在对话里就什么都不做（不抢 Input 的 esc）。"""
        if self.current_view != "chat":
            self._set_view("chat")

    # ------------------------ Public API ------------------------ #

    def set_butler(self, butler):
        self.butler = butler

    def set_command_callback(self, callback):
        self.command_callback = callback

    def on_app_shutdown(self):
        self._stop_event.set()


def run_tui():
    """启动 Butler TUI."""
    run_preflight_check()

    app = ButlerTUI()

    # Try to initialize Butler in headless mode
    try:
        from butler.butler_app import Butler, USBScreen

        usb_screen = USBScreen(40, 8)
        butler = Butler(root=None, usb_screen=usb_screen, headless=True)
        app.set_butler(butler)
        app.set_command_callback(butler.panel_command_handler)

        # Subscribe to event bus for UI updates
        def ui_output_handler(message, tag, response_id):
            app.enqueue_message("chat", {"text": message, "tag": tag})

        event_bus.subscribe("ui_output", ui_output_handler)

        # Start Butler background
        butler.main()
    except Exception as e:
        logger.warning(f"Butler 初始化失败 (TUI 将以演示模式运行): {e}")
        app.status_message = "演示模式 - Butler 未连接"

    try:
        app.run()
    except Exception as e:
        logger.error(f"TUI 运行异常: {e}")
        import traceback

        traceback.print_exc()
    finally:
        app.on_app_shutdown()
        if app.butler:
            with contextlib.suppress(Exception):
                app.butler._handle_exit()


if __name__ == "__main__":
    run_tui()
