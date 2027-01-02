"""TUI 事件回调：由 ButlerTUI 继承，不再堆在 main.py 里。

拆分说明
--------
这些方法原来都是 ``ButlerTUI`` 的成员，156 个方法挤在 3600 行的类里，
改一个按钮的响应要先翻过几千行。它们全部只依赖 ``self``（不引用 main.py
的模块级名字），所以搬进 mixin 不改任何行为：MRO 里 ``ButlerTUI`` 仍在最前，
方法解析顺序不变，装饰器照旧生效。

新增事件回调用 ``@on(...)`` 装饰即可，写在这个文件里。
"""

from __future__ import annotations

import contextlib
import json

from textual import on
from textual.widgets import Button, DataTable, Input, Label, ListView, Tabs, Tree

from butler.core.reading.rate import save_default_rate
from butler.tui.content_panels import ReaderPanel
from butler.tui.mixins._wiring import install_textual_handlers
from butler.tui.widgets import RateSlider


class EventHandlersMixin:
    """按钮 / 列表 / 输入框 / 标签页的事件回调。"""

    @on(ListView.Selected, "#nav-list")
    def _on_nav_selected(self, event):
        li = event.item
        key = getattr(li, "nav_key", None)
        if key:
            self._set_view(key)

    @on(Input.Submitted, "#chat-input")
    def _on_chat_submit(self, event):
        text = event.value.strip()
        if not text:
            return
        self._hide_hints()
        self._handle_chat_input(text)
        event.input.value = ""

    def _on_input_changed(self, event: Input.Changed):
        """实时命令建议 - 输入 / 时即时显示匹配的命令."""
        text = event.value
        # 输入框有焦点时 ? 会被当成字符，所以单独一个 ? 就开快捷键面板
        if text == "?":
            event.input.value = ""
            self.action_shortcuts()
            return
        # 非命令输入，隐藏建议
        if not text.startswith("/"):
            self._hide_hints()
            return
        # 已输入空格表示命令名已完成，进入参数阶段，不再建议
        cmd_part = text[1:]
        if " " in cmd_part:
            self._hide_hints()
            return
        cmd_part = cmd_part.strip()

        from butler.tui.command_catalog import find_command

        results = find_command(cmd_part, limit=8)
        if results:
            self._hint_results = [c for c, _ in results]
            self._hint_index = 0
            self._render_hints()
        else:
            self._hide_hints()

    @on(Tabs.TabActivated, "#view-tools Tabs")
    def _on_tools_tab_changed(self, event):
        if event.tab:
            self._update_tools_content(event.tab.id)

    @on(Button.Pressed, "#tool-crawl-url")
    def _on_tool_crawl(self, _event):
        self._append_chat("爬取工具: 请输入 URL", "system")
        # Prompt user in chat
        self._prompt_and_execute("crawl_url", "请输入要爬取的 URL:")

    @on(Button.Pressed, "#tool-email-send")
    def _on_tool_email(self, _event):
        self._prompt_and_execute("email", "请输入收件人、主题和正文 (格式: to | subject | body):")

    @on(Button.Pressed, "#tool-weather")
    def _on_tool_weather_btn(self, _event):
        self._prompt_and_execute("weather", "请输入城市名称:")

    @on(Button.Pressed, "#tool-translate")
    def _on_tool_translate_btn(self, _event):
        self._prompt_and_execute("translate", "请输入要翻译的文本:")

    @on(Button.Pressed, "#tool-img-search")
    def _on_tool_img_btn(self, _event):
        self._prompt_and_execute("img_search", "请输入图片搜索关键词:")

    @on(Button.Pressed, "#tool-encrypt")
    def _on_tool_encrypt_btn(self, _event):
        self._prompt_and_execute("encrypt", "请输入要加密的文件路径:")

    @on(Button.Pressed, "#tool-decrypt")
    def _on_tool_decrypt_btn(self, _event):
        self._prompt_and_execute("decrypt", "请输入要解密的文件路径:")

    @on(Button.Pressed, "#tool-audit-security")
    def _on_tool_audit_btn(self, _event):
        self._execute_tool("audit_security", {})

    @on(Button.Pressed, "#tool-convert")
    def _on_tool_convert_btn(self, _event):
        self._prompt_and_execute(
            "convert", "请输入 输入文件路径 和 输出文件路径 (格式: input -> output):"
        )

    @on(Button.Pressed, "#tool-file-mgr")
    def _on_tool_file_btn(self, _event):
        self._prompt_and_execute(
            "file", "文件操作 (create/read/delete/list)，输入: operation | path [| content]:"
        )

    @on(Button.Pressed, "#tool-monitor")
    def _on_tool_monitor_btn(self, _event):
        self._execute_tool("monitor", {})

    @on(Button.Pressed, "#tool-dependency")
    def _on_tool_dep_btn(self, _event):
        self._prompt_and_execute(
            "dependency", "依赖管理 (install/all/setup)，输入: operation [| package]:"
        )

    @on(Button.Pressed, "#tool-doctor")
    def _on_tool_doctor_btn(self, _event):
        self._execute_tool("doctor", {})

    @on(Button.Pressed, "#tool-skills-list")
    def _on_tool_skills_btn(self, _event):
        self._execute_tool("skills_list", {})

    @on(Button.Pressed, "#skill-btn-markitdown")
    def _on_skill_markitdown(self, _event):
        self._prompt_and_execute("skill_markitdown", "请输入要转换的文件路径:")

    @on(Button.Pressed, "#skill-btn-docx-read")
    def _on_skill_docx_read(self, _event):
        self._prompt_and_execute("skill_docx", "请输入 Word 文档路径:")
        self._pending_tool = "skill_docx"
        self._pending_tool_params = {"action": "read"}

    @on(Button.Pressed, "#skill-btn-docx-create")
    def _on_skill_docx_create(self, _event):
        self._append_chat("创建 Word 文档，请输入: -o <路径> -t <标题> -c <内容>", "system")
        self._pending_tool = "skill_docx"
        self._pending_tool_params = {"action": "create"}

    @on(Button.Pressed, "#skill-btn-pdf-extract")
    def _on_skill_pdf_extract(self, _event):
        self._prompt_and_execute("skill_pdf", "请输入 PDF 文件路径:")
        self._pending_tool = "skill_pdf"
        self._pending_tool_params = {"action": "extract_text"}

    @on(Button.Pressed, "#skill-btn-pdf-merge")
    def _on_skill_pdf_merge(self, _event):
        self._append_chat("合并 PDF，请输入: -i <文件1,文件2> -o <输出路径>", "system")
        self._pending_tool = "skill_pdf"
        self._pending_tool_params = {"action": "merge"}

    @on(Button.Pressed, "#skill-btn-pdf-split")
    def _on_skill_pdf_split(self, _event):
        self._prompt_and_execute("skill_pdf", "请输入要拆分的 PDF 文件路径:")
        self._pending_tool = "skill_pdf"
        self._pending_tool_params = {"action": "split"}

    @on(Button.Pressed, "#skill-btn-format-convert")
    def _on_skill_format_convert(self, _event):
        self._append_chat("格式转换，请输入: -i <输入文件> -f <docx|epub|png|html>", "system")
        self._pending_tool = "skill_format_convert"

    @on(Button.Pressed, "#skill-btn-archive-compress")
    def _on_skill_archive_compress(self, _event):
        self._append_chat("压缩文件，请输入: -o <输出路径> -t <目标> [-p <密码>]", "system")
        self._pending_tool = "skill_archive_compress"

    @on(Button.Pressed, "#skill-btn-archive-extract")
    def _on_skill_archive_extract(self, _event):
        self._append_chat("解压文件，请输入: -i <压缩包> [-d <目录>] [-p <密码>]", "system")
        self._pending_tool = "skill_archive_extract"

    @on(Button.Pressed, "#skill-btn-archive-list")
    def _on_skill_archive_list(self, _event):
        self._prompt_and_execute("skill_archive", "请输入压缩包路径:")
        self._pending_tool = "skill_archive"
        self._pending_tool_params = {"action": "list_contents"}

    @on(Button.Pressed, "#skill-btn-uninstaller")
    def _on_skill_uninstaller(self, _event):
        self._execute_tool("skill_uninstaller", {"action": "list"})

    @on(Button.Pressed, "#skill-btn-sys-clean")
    def _on_skill_sys_clean(self, _event):
        self._execute_tool("skill_sys_clean", {"action": "clean"})

    @on(Button.Pressed, "#skill-btn-media-scan")
    def _on_skill_media_scan(self, _event):
        self._execute_tool("skill_media_scan", {})

    @on(Button.Pressed, "#skill-btn-storage-hub")
    def _on_skill_storage_hub(self, _event):
        self._execute_tool("skill_storage_hub", {"action": "list"})

    @on(Button.Pressed, "#skill-btn-clip-magic")
    def _on_skill_clip_magic(self, _event):
        self._execute_tool("skill_clip_magic", {})

    @on(Button.Pressed, "#skill-btn-sec-scan")
    def _on_skill_sec_scan(self, _event):
        self._prompt_and_execute("skill_sec_scan", "请输入目标 IP 地址:")

    @on(Button.Pressed, "#skill-btn-web-sec")
    def _on_skill_web_sec(self, _event):
        self._append_chat("Web 安全测试，请输入: -t <URL> [-m recon|scan|full]", "system")
        self._pending_tool = "skill_web_sec_test"

    @on(Button.Pressed, "#skill-btn-uninstall-scan")
    def _on_skill_uninstall_scan(self, _event):
        self._prompt_and_execute("skill_uninstall_scan", "请输入要扫描残留的软件名:")

    @on(Button.Pressed, "#skill-btn-uninstall-do")
    def _on_skill_uninstall_do(self, _event):
        self._append_chat("深度卸载，请输入: -n <软件名> [--no-dry-run]", "system")
        self._pending_tool = "skill_uninstall_do"

    @on(Button.Pressed, "#skill-btn-junk-scan")
    def _on_skill_junk_scan(self, _event):
        self._execute_tool("skill_junk_scan", {})

    @on(Button.Pressed, "#skill-btn-junk-clean")
    def _on_skill_junk_clean(self, _event):
        self._append_chat("清理垃圾，请输入: [--no-dry-run] (默认仅模拟)", "system")
        self._pending_tool = "skill_junk_clean"

    @on(Button.Pressed, "#skill-btn-sys-info")
    def _on_skill_sys_info(self, _event):
        self._execute_tool("skill_sys_info", {})

    @on(Button.Pressed, "#skill-btn-top-procs")
    def _on_skill_top_procs(self, _event):
        self._append_chat("Top 进程，请输入: [-s cpu|memory] [-n <数量>]", "system")
        self._pending_tool = "skill_top_procs"

    @on(Button.Pressed, "#skill-btn-track-start")
    def _on_skill_track_start(self, _event):
        self._execute_tool("skill_track_start", {})

    @on(Button.Pressed, "#skill-btn-track-stop")
    def _on_skill_track_stop(self, _event):
        self._execute_tool("skill_track_stop", {})

    @on(Button.Pressed, "#skill-btn-track-clean")
    def _on_skill_track_clean(self, _event):
        self._execute_tool("skill_track_clean", {})

    @on(Button.Pressed, "#skill-btn-cloud-list")
    def _on_skill_cloud_list(self, _event):
        self._append_chat("列出云盘文件，请输入: -d <云盘ID> [-p <路径>]", "system")
        self._pending_tool = "skill_cloud_list"

    @on(Button.Pressed, "#skill-btn-cloud-search")
    def _on_skill_cloud_search(self, _event):
        self._prompt_and_execute("skill_cloud_search", "请输入搜索关键词:")

    @on(Button.Pressed, "#skill-btn-cloud-status")
    def _on_skill_cloud_status(self, _event):
        self._prompt_and_execute("skill_cloud_status", "请输入传输任务ID:")

    @on(Button.Pressed, "#skill-btn-cloud-dup")
    def _on_skill_cloud_dup(self, _event):
        self._execute_tool("skill_cloud_duplicates", {})

    @on(Button.Pressed, "#skill-btn-clip-stop")
    def _on_skill_clip_stop(self, _event):
        self._execute_tool("skill_stop", {"skill": "clip_magic"})

    @on(Button.Pressed, "#skill-btn-clip-status")
    def _on_skill_clip_status(self, _event):
        self._execute_tool("skill_status", {"skill": "clip_magic"})

    @on(Button.Pressed, "#skill-btn-clip-history")
    def _on_skill_clip_history(self, _event):
        self._execute_tool("skill_clip_history", {})

    @on(Button.Pressed, "#skill-btn-all-status")
    def _on_skill_all_status(self, _event):
        self._execute_tool("skill_status", {"skill": ""})

    @on(Tabs.TabActivated, "#view-memory Tabs")
    def _on_memory_tab_changed(self, event):
        tab_id = event.tab.id if event.tab else None
        if tab_id:
            self._update_memory_content(tab_id)

    @on(Button.Pressed, "#btn-new-task")
    def _on_new_task(self, _event):
        self._append_chat("新建任务功能 (需要完整运行时)", "system")

    @on(Button.Pressed, "#btn-refresh-tasks")
    def _on_refresh_tasks(self, _event):
        self._refresh_tasks()

    @on(Tabs.TabActivated, "#skills-tab-user")
    def _on_skills_tab_user(self, event):
        self._skill_current_tab = "user"
        tree_user = self.query_one("#skills-tree-user", Tree)
        tree_agent = self.query_one("#skills-tree-agent", Tree)
        if tree_user:
            tree_user.display = True
        if tree_agent:
            tree_agent.display = False
        self._skill_selected_id = None
        self._update_skill_action_bar()

    @on(Tabs.TabActivated, "#skills-tab-agent")
    def _on_skills_tab_agent(self, event):
        self._skill_current_tab = "agent"
        tree_user = self.query_one("#skills-tree-user", Tree)
        tree_agent = self.query_one("#skills-tree-agent", Tree)
        if tree_user:
            tree_user.display = False
        if tree_agent:
            tree_agent.display = True
        self._skill_selected_id = None
        self._update_skill_action_bar()

    @on(Tree.NodeHighlighted, "#skills-tree-user")
    def _on_skill_tree_user_highlighted(self, event):
        node = event.node
        if node and hasattr(node, "skill_id"):
            self._skill_selected_id = (node.skill_id, "user")
            self._update_skill_action_bar()

    @on(Tree.NodeHighlighted, "#skills-tree-agent")
    def _on_skill_tree_agent_highlighted(self, event):
        node = event.node
        if node and hasattr(node, "skill_id"):
            self._skill_selected_id = (node.skill_id, "agent")
            self._update_skill_action_bar()

    @on(Button.Pressed, "#btn-skill-run")
    def _on_skill_run_clicked(self, _event):
        if not self._skill_selected_id:
            self._append_chat("请先从技能树中选择一个技能", "system")
            return
        skill_id, access_level = self._skill_selected_id
        if access_level != "user":
            self._append_chat(f"❌ {skill_id} 是 Agent 技能，只能通过 AI 对话调用", "error")
            return
        self._append_chat(f"▶ 正在运行技能: {skill_id}", "system")
        self._execute_tool(f"skill_{skill_id}", {"action": "run"})

    @on(Button.Pressed, "#btn-skill-view")
    def _on_skill_view_clicked(self, _event):
        if not self._skill_selected_id:
            self._append_chat("请先从技能树中选择一个技能", "system")
            return
        skill_id, access_level = self._skill_selected_id
        skills = self._discover_skills_local()
        if skill_id in skills:
            from butler.core.skill_registry import read_skill_contents

            path = skills[skill_id]
            contents = read_skill_contents(path)
            if contents:
                self._append_chat(f" {skill_id} SKILL.md 指令:\n{'─' * 40}", "system")
                self._append_chat(contents[:2000], "ai")
            else:
                manifest_path = path / "manifest.json"
                if manifest_path.exists():
                    try:
                        data = json.loads(manifest_path.read_text(encoding="utf-8"))
                        self._append_chat(
                            f" {skill_id} manifest.json:\n{json.dumps(data, ensure_ascii=False, indent=2)}",
                            "ai",
                        )
                    except Exception:
                        self._append_chat("❌ 读取 manifest.json 失败", "error")
                else:
                    self._append_chat(f"  {skill_id} 无 SKILL.md 或 manifest.json", "system")

    @on(Button.Pressed, "#btn-skill-info")
    def _on_skill_info_clicked(self, _event):
        if not self._skill_selected_id:
            self._append_chat("请先从技能树中选择一个技能", "system")
            return
        skill_id, access_level = self._skill_selected_id
        self._append_chat(f"技能详情: {skill_id}", "system")
        meta = self._load_skill_meta_local(skill_id)
        if meta:
            access_info = "可调用技能" if access_level == "user" else " Agent 技能 (AI-only)"
            self._append_chat(f"类型: {access_info}", "ai")
            for key in ["name", "version", "description", "author", "format"]:
                if meta.get(key):
                    self._append_chat(f"  {key}: {meta[key]}", "ai")
            if meta.get("actions"):
                self._append_chat(f"动作: {', '.join(meta['actions'])}", "ai")
            if access_level == "agent":
                self._append_chat("此技能无 Python 入口，仅能通过 AI 对话使用", "system")
                self._append_chat("如需手动调用，需在目录中添加 main.py 或 __init__.py", "system")

    @on(Button.Pressed, "#btn-refresh-skills")
    def _on_refresh_skills(self, _event):
        self._refresh_skills()

    @on(Button.Pressed, "#btn-refresh-tool-list")
    def _on_refresh_tools(self, _event):
        self._refresh_tools()

    @on(DataTable.CellSelected, "#tools-table")
    def _on_tool_selected(self, event):
        table = self.query_one("#tools-table", DataTable)
        if not table:
            return
        row = event.row
        if row < len(table.get_column(0)):
            name = table.get_column(0)[row]
            self._tool_selected = name
            label = self.query_one("#tool-selected-label", Label)
            if label:
                label.update(f"已选择: {name}")

    @on(Button.Pressed, "#btn-tool-info")
    def _on_tool_info(self, _event):
        if not self._tool_selected:
            self._append_chat("请先从列表中选择一个工具", "system")
            return
        name = self._tool_selected
        self._append_chat(f"工具详情: {name}", "system")
        try:
            from butler.core.tool_bridge import ToolContext

            ctx = ToolContext()
            info = ctx.info(name)
            if info:
                self._append_chat(f"描述: {info['description']}", "ai")
                self._append_chat(f"权限: {info['permission_level']}", "ai")
                self._append_chat(f"只读: {'是' if info['is_read_only'] else '否'}", "ai")
                self._append_chat(f"破坏性: {'是' if info['is_destructive'] else '否'}", "ai")
                schema = info.get("parameters_schema", {})
                if schema.get("properties"):
                    self._append_chat("参数:", "ai")
                    required = schema.get("required", [])
                    for pname, pdef in schema["properties"].items():
                        req = " (必填)" if pname in required else ""
                        self._append_chat(
                            f"    - {pname} [{pdef.get('type', 'string')}]{req}: {pdef.get('description', '')}",
                            "ai",
                        )
        except Exception as e:
            self._append_chat(f"❌ 获取工具信息失败: {e}", "error")

    @on(Button.Pressed, "#btn-tool-run")
    def _on_tool_run(self, _event):
        if not self._tool_selected:
            self._append_chat("请先从列表中选择一个工具", "system")
            return
        name = self._tool_selected
        self._append_chat(f"▶ 执行工具: {name}", "system")
        try:
            from butler.core.tool_bridge import ToolContext

            ctx = ToolContext()
            result = ctx.execute(name)
            if result.get("success"):
                content = result.get("content", "")
                self._append_chat(f"✅ 执行成功\n{content[:2000]}", "ai")
            else:
                self._append_chat(f"❌ 执行失败: {result.get('error', 'Unknown')}", "error")
        except Exception as e:
            self._append_chat(f"❌ 执行异常: {e}", "error")

    @on(Button.Pressed, "#btn-list-pkgs")
    def _on_list_pkgs(self, _event):
        self._refresh_packages()

    @on(Button.Pressed, "#btn-install-pkg")
    def _on_install_pkg(self, _event):
        path_input = self.query_one("#pkg-path", Input)
        if not path_input or not path_input.value.strip():
            self._append_chat("请先输入包路径", "error")
            return
        path = path_input.value.strip()
        self._append_chat(f"正在安装包: {path}", "system")
        try:
            from butler.package_runtime.loader import PackageLoader

            loader = PackageLoader()
            if loader.install(path):
                self._append_chat(f"✅ 包安装成功: {path}", "ok")
                self._refresh_packages()
            else:
                self._append_chat(f"❌ 包安装失败: {path}", "error")
        except Exception as e:
            self._append_chat(f"❌ 安装异常: {e}", "error")

    @on(Button.Pressed, "#btn-refresh-agents")
    def _on_refresh_agents(self, _event):
        self._refresh_agents()

    @on(Button.Pressed, "#btn-run-agent")
    def _on_run_agent(self, _event):
        role_input = self.query_one("#agent-role", Input)
        task_input = self.query_one("#agent-task", Input)
        if not role_input or not role_input.value.strip():
            self._append_chat("请输入员工角色名称", "error")
            return
        if not task_input or not task_input.value.strip():
            self._append_chat("请输入任务描述", "error")
            return

        role = role_input.value.strip()
        task = task_input.value.strip()
        self._append_chat(f"指派任务给 [{role}]: {task}", "system")

        try:
            from butler.agent.agent import Agent

            agent = Agent(role=role)
            self._append_chat(f"⏳ 员工 [{role}] 正在执行任务...", "system")
            result = agent.run_task(task)
            self._append_chat(f"✅ 任务完成: {result.get('status', 'unknown')}", "ok")
            if result.get("report"):
                self._append_chat(f"汇报:\n{result['report']}", "ai")
        except Exception as e:
            self._append_chat(f"❌ 执行失败: {e}", "error")

    @on(Button.Pressed, "#btn-refresh-tm")
    def _on_refresh_tm(self, _event):
        self._refresh_timemachine()

    @on(Tabs.TabActivated, "#view-settings Tabs")
    def _on_settings_tab_changed(self, event):
        tab_id = getattr(getattr(event, "tab", None), "id", None)
        if tab_id:
            self._render_settings_tab(str(tab_id))

    @on(RateSlider.Changed)
    def _on_speech_rate_changed(self, event):
        """语速条变了：写回配置 + 同步另一处滑块 + 让正在朗读的书下一段就换速。"""
        value = save_default_rate(event.value)
        for selector in ("#settings-rate", "#reader-rate"):
            with contextlib.suppress(Exception):
                slider = self.query_one(selector, RateSlider)
                if slider is not event.slider:
                    slider.set_value(value, notify=False)
        with contextlib.suppress(Exception):
            panel = self.query_one("#view-reader", ReaderPanel)
            panel.apply_rate(value, notify=False)
        with contextlib.suppress(Exception):
            self._update_status(f"语速 {value:.2f}x")


install_textual_handlers(EventHandlersMixin)
