"""TUI 命令执行链：把一条输入解析成动作并真的执行。

从 ``butler/tui/main.py`` 拆出来的第二批。这些方法负责：
- ``_try_linux_command`` / ``_try_tool_command``：判断输入是不是内置命令或工具指令
- ``_dispatch_catalog_command``：按命令目录分发
- ``_execute_tool``：真正调用工具并回填结果
- ``_parse_*_input`` / ``_tool_*``：各类输入的解析与单项工具入口

它们只依赖 ``self`` 和下面 import 的符号，MRO 保持 ``ButlerTUI`` 在最前，
行为与拆分前一致。
"""

from __future__ import annotations

import logging

logger = logging.getLogger("ButlerTUI")


class CommandExecutionMixin:
    """输入 -> 命令判定 -> 工具执行。"""

    def _parse_pending_input(self, pending: str, text: str, preset: dict) -> dict:
        """解析 pending tool 的用户输入, 支持 Linux 选项和简单位置参数."""
        from butler.tui.command_catalog import FLAG_REGISTRY
        from butler.tui.linux_parser import merge_flags_with_defs, parse_pipeline

        # 反向查找命令名
        cmd_name = pending.replace("skill_", "").replace("skill_", "")
        # 找到对应的 FLAG_REGISTRY 条目
        flag_defs = None
        for cname, defs in FLAG_REGISTRY.items():
            tool_entry = self._CMD_TO_TOOL.get(cname)
            if tool_entry and tool_entry[0] == pending:
                flag_defs = defs
                cmd_name = cname
                break

        # 如果输入包含选项 (- 或 --), 用 Linux 解析器
        if flag_defs is not None and text.strip().startswith("-"):
            pipeline = parse_pipeline(f"{cmd_name} {text}")
            if pipeline.stages:
                params = merge_flags_with_defs(pipeline.stages[0], flag_defs)
                params.update(preset)
                return params

        # 退化为简单位置参数映射
        params = {}
        if flag_defs:
            positionals = text.split()
            pos_idx = 0
            for fd in flag_defs:
                if fd.required and pos_idx < len(positionals):
                    params[fd.dest] = positionals[pos_idx]
                    pos_idx += 1
            if pos_idx < len(positionals):
                params["__positionals__"] = positionals[pos_idx:]
        else:
            # 无 flag_defs, 整行作为单个参数
            params = {"arg": text.strip()}

        params.update(preset)
        return params

    def _try_linux_command(self, text: str) -> bool:
        """尝试解析并执行 Linux 风格命令 (无 / 前缀)."""
        from butler.tui.command_catalog import _BY_ALIAS, _BY_NAME, FLAG_REGISTRY
        from butler.tui.linux_parser import format_help, merge_flags_with_defs, parse_pipeline
        from butler.tui.os_command_adapter import (
            execute_os_command,
            is_os_command,
            list_os_commands,
        )

        pipeline = parse_pipeline(text)
        if not pipeline.stages:
            return False

        first = pipeline.stages[0]
        cmd_name = first.name.lower()

        # ── 命令解释器 / 翻译器 / 对比器 ──
        if cmd_name in ("cmd_explain", "explain"):
            from butler.tui.os_command_adapter import explain_command

            flag_defs = FLAG_REGISTRY.get(cmd_name, [])
            params = merge_flags_with_defs(first, flag_defs)
            target_cmd = params.get("cmd_name", "")
            args_raw = params.get("args", "")
            args_list = args_raw.split() if args_raw else None
            if not target_cmd:
                self._append_chat(
                    "用法:\n"
                    "  cmd_explain -c <命令名>       # 解释命令 + 三平台翻译\n"
                    "  cmd_explain -c ls -a '-la /tmp'  # 附参数说明\n"
                    "别名: explain\n",
                    "system",
                )
                return True
            self._append_chat(explain_command(target_cmd, args_list), "ai")
            return True

        if cmd_name == "cmd_translate":
            from butler.tui.os_command_adapter import translate_command_line

            flag_defs = FLAG_REGISTRY.get(cmd_name, [])
            params = merge_flags_with_defs(first, flag_defs)
            cmd_line = params.get("command_line", "")
            target_os = params.get("target_os", "")
            if not cmd_line:
                self._append_chat(
                    "用法:\n"
                    "  cmd_translate -c 'ls -la /home'          # 翻译到三平台\n"
                    "  cmd_translate -c 'dir /s' -t linux       # 翻译到指定平台\n"
                    "  cmd_translate -c 'grep error log' -t windows\n",
                    "system",
                )
                return True
            if target_os and target_os.lower() in ("linux", "windows", "macos"):
                result = translate_command_line(cmd_line, target_os.lower())
                self._append_chat(
                    f"翻译到 {target_os.upper()}:\n  输入: {cmd_line}\n  输出: {result}", "ai"
                )
            else:
                lines = [f"跨平台翻译: {cmd_line}\n"]
                for os_name in ("linux", "windows", "macos"):
                    translated = translate_command_line(cmd_line, os_name)
                    lines.append(f"  {os_name.upper():<9}   {translated}")
                self._append_chat("\n".join(lines), "ai")
            return True

        if cmd_name in ("cmd_compare", "compare"):
            from butler.tui.os_command_adapter import compare_commands

            flag_defs = FLAG_REGISTRY.get(cmd_name, [])
            params = merge_flags_with_defs(first, flag_defs)
            commands_str = params.get("commands", "")
            # 优先用 --list, 退化为位置参数
            if commands_str:
                if "," in commands_str:
                    cmd_list = [s.strip() for s in commands_str.split(",")]
                else:
                    cmd_list = commands_str.split()
            else:
                cmd_list = list(first.positionals)
            if not cmd_list:
                self._append_chat(
                    "用法:\n"
                    "  cmd_compare 'ls -la' 'grep pattern file'\n"
                    "  cmd_compare ls, grep, ping, find\n"
                    "  compare -l 'ls -la,dir,find'\n"
                    "别名: compare\n",
                    "system",
                )
                return True
            self._append_chat(compare_commands(cmd_list), "ai")
            return True

        # ── 优先检查 OS 原生命令 (ls, cat, grep, ping, ps...) ──
        if is_os_command(cmd_name):
            # 特殊处理: os_help 命令
            if cmd_name in ("os_help", "oslist", "oscommands"):
                self._append_chat(list_os_commands(), "ai")
                return True

            # 收集位置参数和选项, 组合为 args
            args = list(first.positionals)
            for key, val in first.flags.items():
                if key == "__help__":
                    # OS 命令的 --help: 显示 man 风格信息
                    resolved = __import__(
                        "butler.tui.os_command_adapter", fromlist=["resolve_command"]
                    ).resolve_command(cmd_name)
                    resolved_str = " ".join(resolved) if resolved else "N/A"
                    self._append_chat(
                        f"命令: {cmd_name}\n"
                        f"平台映射: {resolved_str}\n"
                        f"用法: {cmd_name} [选项] [参数]\n"
                        f"支持管道 | 和重定向 >",
                        "system",
                    )
                    return True
                if val is True:
                    args.append(f"--{key}")
                else:
                    args.append(f"--{key}" if len(key) > 1 else f"-{key}")
                    args.append(str(val))

            # 处理管道: 先执行 OS 命令, 再用管道处理结果
            if len(pipeline.stages) > 1 or pipeline.redirect_to:
                result = execute_os_command(cmd_name, args)
                result_str = result.output if result.success else result.output

                # 重定向
                if pipeline.redirect_to and not pipeline.stages[1:]:
                    try:
                        with open(pipeline.redirect_to, "w", encoding="utf-8") as f:
                            f.write(result_str)
                        self._append_chat(f"✅ 输出已保存到 {pipeline.redirect_to}", "ok")
                    except Exception as e:
                        self._append_chat(f"❌ 写入失败: {e}", "error")
                    return True

                # 管道处理
                for stage in pipeline.stages[1:]:
                    pipe_cmd = stage.name.lower()
                    if is_os_command(pipe_cmd):
                        # 管道中也是 OS 命令 (如 grep), 将前一结果作为输入
                        pipe_args = list(stage.positionals)
                        # 用 echo 管道方式或直接用内置处理
                        if pipe_cmd in ("grep", "findstr"):
                            keyword = " ".join(pipe_args) if pipe_args else ""
                            ignore_case = stage.flags.get("i") or stage.flags.get("ignore-case")
                            if ignore_case:
                                filtered = [
                                    ln
                                    for ln in result_str.split("\n")
                                    if keyword.lower() in ln.lower()
                                ]
                            else:
                                filtered = [ln for ln in result_str.split("\n") if keyword in ln]
                            result_str = "\n".join(filtered) if filtered else "(无匹配)"
                        elif pipe_cmd in ("head",):
                            n = int(pipe_args[0]) if pipe_args else 10
                            result_str = "\n".join(result_str.split("\n")[:n])
                        elif pipe_cmd in ("tail",):
                            n = int(pipe_args[0]) if pipe_args else 10
                            result_str = "\n".join(result_str.split("\n")[-n:])
                        elif pipe_cmd in ("wc",):
                            lines = result_str.strip().split("\n") if result_str.strip() else []
                            result_str = f"{len(lines)} 行"
                        elif pipe_cmd in ("sort",):
                            result_str = "\n".join(sorted(result_str.split("\n")))
                        elif pipe_cmd in ("uniq",):
                            seen = set()
                            uniq_lines = []
                            for ln in result_str.split("\n"):
                                if ln not in seen:
                                    seen.add(ln)
                                    uniq_lines.append(ln)
                            result_str = "\n".join(uniq_lines)
                        else:
                            # 通用: 直接执行 OS 命令, 通过 stdin 传数据
                            import subprocess

                            try:
                                r = subprocess.run(
                                    __import__(
                                        "butler.tui.os_command_adapter",
                                        fromlist=["resolve_command"],
                                    ).resolve_command(pipe_cmd)
                                    + pipe_args,
                                    input=result_str,
                                    capture_output=True,
                                    text=True,
                                    timeout=30,
                                )
                                result_str = r.stdout if r.stdout else "(无输出)"
                            except Exception:
                                self._append_chat(
                                    f"  | {pipe_cmd} (管道命令失败, 已跳过)", "system"
                                )
                    else:
                        self._append_chat(f"  | {pipe_cmd} (不支持的管道命令, 已跳过)", "system")

                # 重定向在管道之后
                if pipeline.redirect_to:
                    try:
                        with open(pipeline.redirect_to, "w", encoding="utf-8") as f:
                            f.write(result_str)
                        self._append_chat(f"✅ 输出已保存到 {pipeline.redirect_to}", "ok")
                    except Exception as e:
                        self._append_chat(f"❌ 写入失败: {e}", "error")
                else:
                    tag = "ok" if result.success else "error"
                    prefix = "" if result.success else "❌ "
                    self._append_chat(f"{prefix}{result_str}", tag)
                return True

            # 无管道: 直接执行
            result = execute_os_command(cmd_name, args)
            tag = "ok" if result.success else "error"
            if result.success:
                self._append_chat(result.output, tag)
            else:
                self._append_chat(f"❌ {result.output}", tag)
            return True

        # 检查是否是 Butler 内置命令
        entry = _BY_NAME.get(cmd_name) or _BY_ALIAS.get(cmd_name)
        if not entry and cmd_name not in FLAG_REGISTRY:
            return False

        # 处理 --help / -h
        if first.flags.get("__help__"):
            flag_defs = FLAG_REGISTRY.get(cmd_name, [])
            help_text = format_help(
                cmd_name,
                entry.description if entry else "",
                entry.detail if entry else "",
                flag_defs,
                entry.example if entry else "",
            )
            self._append_chat(help_text, "system")
            return True

        # 查找 tool 映射
        tool_mapping = self._CMD_TO_TOOL.get(cmd_name)
        if not tool_mapping:
            return False

        tool_name, extra_params = tool_mapping
        flag_defs = FLAG_REGISTRY.get(cmd_name, [])
        params = merge_flags_with_defs(first, flag_defs)
        params.update(extra_params)

        # 处理 --no-dry-run 布尔开关
        if params.pop("no_dry_run", None):
            params["dry_run"] = False
        elif "dry_run" not in params:  # noqa: SIM102 - 拆开写更清楚：外层是守卫，内层是动作
            # 默认 dry_run=True (仅对需要它的命令)
            if tool_name in ("skill_uninstall_do", "skill_junk_clean"):  # noqa: SIM102 - 与上面的 elif 分支语义分开
                params["dry_run"] = True

        # 处理 > 重定向
        if pipeline.redirect_to:
            result = self._execute_tool_capture(tool_name, params)
            if result is not None:
                try:
                    with open(pipeline.redirect_to, "w", encoding="utf-8") as f:
                        f.write(str(result))
                    self._append_chat(f"✅ 输出已保存到 {pipeline.redirect_to}", "ok")
                except Exception as e:
                    self._append_chat(f"❌ 写入文件失败: {e}", "error")
            return True

        # 处理 | 管道
        if len(pipeline.stages) > 1:
            result = self._execute_tool_capture(tool_name, params)
            if result is not None:
                result_str = str(result)
                # 将结果传递给后续管道命令
                for _i, stage in enumerate(pipeline.stages[1:], 1):
                    pipe_cmd = stage.name.lower()
                    if pipe_cmd in ("grep", "find", "filter"):
                        # 简易 grep: 按关键词过滤结果行
                        keyword = stage.positionals[0] if stage.positionals else ""
                        if stage.flags.get("i") or stage.flags.get("ignore-case"):
                            filtered = [
                                ln for ln in result_str.split("\n") if keyword.lower() in ln.lower()
                            ]
                        else:
                            filtered = [ln for ln in result_str.split("\n") if keyword in ln]
                        result_str = "\n".join(filtered) if filtered else "(无匹配)"
                    elif pipe_cmd in ("head", "first"):
                        n = int(stage.positionals[0]) if stage.positionals else 10
                        result_str = "\n".join(result_str.split("\n")[:n])
                    elif pipe_cmd in ("tail", "last"):
                        n = int(stage.positionals[0]) if stage.positionals else 10
                        result_str = "\n".join(result_str.split("\n")[-n:])
                    elif pipe_cmd in ("wc", "count"):
                        lines = result_str.strip().split("\n")
                        result_str = f"{len(lines)} 行"
                    elif pipe_cmd in ("sort",):
                        result_str = "\n".join(sorted(result_str.split("\n")))
                    else:
                        self._append_chat(f"  | {pipe_cmd} (不支持管道命令, 已跳过)", "system")
                self._append_chat(result_str, "ai")
            return True

        # 普通单命令执行
        self._execute_tool(tool_name, params)
        return True

    def _execute_tool_capture(self, tool_name: str, params: dict) -> str | None:
        """执行工具并捕获输出文本 (不直接显示到聊天区)."""
        import io

        io.StringIO()
        # 临时替换 _append_chat 以捕获输出
        original_append = self._append_chat
        captured_lines = []

        def capture_append(text, tag="ai"):
            captured_lines.append(text)

        self._append_chat = capture_append
        try:
            self._execute_tool(tool_name, params)
        except Exception as e:
            captured_lines.append(f"❌ 执行异常: {e}")
        finally:
            self._append_chat = original_append
        return "\n".join(captured_lines) if captured_lines else None

    def _try_tool_command(self, text: str) -> bool:
        """尝试将命令解析为工具调用."""
        parts = text[1:].split(None, 1)
        if not parts:
            return False
        name = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        # Tool command mapping
        tool_map = {
            "crawl_url": ("crawl_url", lambda a: {"url": a}),
            "crawl_query": ("crawl_query", lambda a: {"query": a}),
            "email_send": ("email", lambda a: self._parse_email_input(a, "send")),
            "email_recv": ("email", lambda a: {"action": "receive"}),
            "img_search": ("img_search", lambda a: {"query": a}),
            "img_local": ("img_local", lambda a: {"path": a}),
            "weather": ("weather", lambda a: {"city": a}),
            "translate": ("translate", lambda a: {"text": a}),
            "translate_file": ("translate_file", lambda a: {"path": a}),
            "translate_url": ("translate_url", lambda a: {"url": a}),
            "encrypt": ("encrypt", lambda a: {"path": a}),
            "decrypt": ("decrypt", lambda a: {"path": a}),
            "audit_security": ("audit_security", lambda a: {}),
            "audit_dir": ("audit_dir", lambda a: {"path": a}),
            "convert": ("convert", lambda a: self._parse_convert_input(a)),
            "file_create": ("file", lambda a: self._parse_file_input(a, "create")),
            "file_read": ("file", lambda a: {"op": "read", "path": a}),
            "file_delete": ("file", lambda a: {"op": "delete", "path": a}),
            "file_list": ("file", lambda a: {"op": "list", "path": a}),
            "monitor": ("monitor", lambda a: {}),
            "dep_install": (
                "dependency",
                lambda a: {"op": "install", "package": a} if a else {"op": "install"},
            ),
            "dep_all": ("dependency", lambda a: {"op": "install_all"}),
            "dep_setup": ("dependency", lambda a: {"op": "setup_runtime"}),
            "doctor": ("doctor", lambda a: {}),
            "skills_list": ("skills_list", lambda a: {}),
            "skills_find": ("skills_list", lambda a: {}),
            # ── 辅助工具命令 ──
            "tool_list": ("tool_list", lambda a: {}),
            "tool_run": ("tool_run", lambda a: self._parse_tool_run_input(a)),
            "tool_info": ("tool_info", lambda a: {"tool_name": a}),
            # ── 技能命令 (无 AI 可用) ──
            "markitdown": ("skill_markitdown", lambda a: {"path": a}),
            "docx_read": ("skill_docx", lambda a: {"action": "read", "file_path": a}),
            "docx_create": (
                "skill_docx",
                lambda a: self._parse_pipe_input(
                    a, ["output", "title", "content"], {"action": "create"}
                ),
            ),
            "pdf_extract": ("skill_pdf", lambda a: {"action": "extract_text", "file_path": a}),
            "pdf_merge": (
                "skill_pdf",
                lambda a: self._parse_pipe_input(a, ["files", "output"], {"action": "merge"}),
            ),
            "pdf_split": ("skill_pdf", lambda a: {"action": "split", "file_path": a}),
            "archive_compress": (
                "skill_archive",
                lambda a: self._parse_pipe_input(
                    a, ["archive_path", "targets", "password"], {"action": "compress"}
                ),
            ),
            "archive_extract": (
                "skill_archive",
                lambda a: self._parse_pipe_input(
                    a, ["archive_path", "output_dir", "password"], {"action": "extract"}
                ),
            ),
            "archive_list": (
                "skill_archive",
                lambda a: {"action": "list_contents", "archive_path": a},
            ),
            "archive_preview": (
                "skill_archive",
                lambda a: self._parse_pipe_input(
                    a, ["archive_path", "file_in_zip", "password"], {"action": "preview"}
                ),
            ),
            "uninstaller": ("skill_uninstaller", lambda a: self._parse_skill_action(a, "list")),
            "sys_clean": ("skill_sys_clean", lambda a: self._parse_skill_action(a, "help")),
            "media_scan": ("skill_media_scan", lambda a: {}),
            "storage_hub": ("skill_storage_hub", lambda a: self._parse_skill_action(a, "list")),
            "clip_magic": ("skill_clip_magic", lambda a: {}),
            "sec_scan": ("skill_sec_scan", lambda a: {"target": a}),
            "web_sec_test": (
                "skill_web_sec_test",
                lambda a: self._parse_pipe_input(a, ["target", "mode"], {"action": "test"}),
            ),
            "format_convert": (
                "skill_format_convert",
                lambda a: self._parse_pipe_input(a, ["input", "to_fmt"], {"action": "run"}),
            ),
            # ── 技能控制命令 ──
            "skill_stop": ("skill_stop", lambda a: {"skill": a}),
            "skill_status": ("skill_status", lambda a: {"skill": a}),
            "clip_history": ("skill_clip_history", lambda a: {}),
            "uninstall_scan": ("skill_uninstall_scan", lambda a: {"name": a}),
            "uninstall_do": (
                "skill_uninstall_do",
                lambda a: self._parse_pipe_input(a, ["name", "dry_run"], {}),
            ),
            "junk_scan": ("skill_junk_scan", lambda a: self._parse_skill_action(a, "scan")),
            "junk_clean": (
                "skill_junk_clean",
                lambda a: self._parse_pipe_input(a, ["dry_run"], {}),
            ),
            "sys_info": ("skill_sys_info", lambda a: {}),
            "top_procs": ("skill_top_procs", lambda a: self._parse_pipe_input(a, ["sort_by"], {})),
            "cloud_list": (
                "skill_cloud_list",
                lambda a: self._parse_pipe_input(a, ["drive", "path"], {}),
            ),
            "cloud_search": ("skill_cloud_search", lambda a: {"query": a}),
            "cloud_transfer": (
                "skill_cloud_transfer",
                lambda a: self._parse_pipe_input(
                    a, ["src_drive", "dst_drive", "file_name", "source_path", "dst_path"], {}
                ),
            ),
            "cloud_status": ("skill_cloud_status", lambda a: {"task_id": a}),
            "cloud_duplicates": ("skill_cloud_duplicates", lambda a: {}),
            "track_start": ("skill_track_start", lambda a: {}),
            "track_stop": ("skill_track_stop", lambda a: {}),
            "track_clean": ("skill_track_clean", lambda a: {}),
        }

        if name in tool_map:
            tool_name, parser = tool_map[name]
            params = parser(arg)
            self._execute_tool(tool_name, params)
            return True
        return False

    def _parse_tool_input(self, tool_name: str, text: str) -> dict:
        """解析用户对 pending tool 的输入."""
        if tool_name in ("crawl_url",):
            return {"url": text}
        elif tool_name in ("img_search",):
            return {"query": text}
        elif tool_name in ("img_local",):
            return {"path": text}
        elif tool_name in ("weather",):
            return {"city": text}
        elif tool_name in ("encrypt", "decrypt", "audit_dir"):
            return {"path": text}
        elif tool_name in ("translate",):
            return {"text": text}
        elif tool_name == "email":
            return self._parse_email_input(text, "send")
        elif tool_name == "convert":
            return self._parse_convert_input(text)
        elif tool_name == "file":
            return self._parse_file_input(text, "list")
        elif tool_name == "dependency":
            parts = text.split(None, 1)
            op = parts[0] if parts else "install"
            pkg = parts[1] if len(parts) > 1 else ""
            return {"op": op, "package": pkg}
        return {}

    def _parse_email_input(self, text: str, action: str) -> dict:
        """解析邮件输入 (格式: to | subject | body)."""
        parts = [p.strip() for p in text.split("|")]
        result = {"action": action}
        if len(parts) >= 1:
            result["to"] = parts[0]
        if len(parts) >= 2:
            result["subject"] = parts[1]
        if len(parts) >= 3:
            result["body"] = parts[2]
        return result

    def _parse_convert_input(self, text: str) -> dict:
        """解析转换输入 (格式: input -> output 或 input output)."""
        parts = [p.strip() for p in text.split("->", 1)] if "->" in text else text.split(None, 1)
        return {
            "input": parts[0] if len(parts) > 0 else "",
            "output": parts[1] if len(parts) > 1 else "",
        }

    def _parse_file_input(self, text: str, default_op: str) -> dict:
        """解析文件输入 (格式: operation | path [| content])."""
        parts = [p.strip() for p in text.split("|")]
        op = parts[0] if parts else default_op
        path = parts[1] if len(parts) > 1 else ""
        content = parts[2] if len(parts) > 2 else ""
        return {"op": op, "path": path, "content": content}

    def _parse_pipe_input(self, text: str, keys: list, base: dict) -> dict:
        """用 | 分隔参数，按 keys 顺序映射到 dict (合并 base)."""
        result = dict(base)
        if not text:
            return result
        parts = [p.strip() for p in text.split("|")]
        for i, key in enumerate(keys):
            if i < len(parts) and parts[i]:
                result[key] = parts[i]
        return result

    def _parse_skill_action(self, text: str, default_action: str) -> dict:
        """解析技能的 action 参数 (格式: action | arg1 | arg2)."""
        if not text:
            return {"action": default_action}
        parts = [p.strip() for p in text.split("|")]
        result = {"action": parts[0] if parts else default_action}
        for i, part in enumerate(parts[1:], 1):
            result[f"arg{i}"] = part
        return result

    def _parse_tool_run_input(self, text: str) -> dict:
        """解析工具执行输入 (格式: <tool_name> --key value ...)."""
        if not text:
            return {"tool_name": ""}
        parts = text.strip().split()
        if not parts:
            return {"tool_name": ""}
        tool_name = parts[0]
        args = {}
        i = 1
        while i < len(parts):
            arg = parts[i]
            if arg.startswith("--"):
                key = arg[2:]
                if i + 1 < len(parts) and not parts[i + 1].startswith("--"):
                    args[key] = parts[i + 1]
                    i += 2
                else:
                    args[key] = True
                    i += 1
            elif arg.startswith("-"):
                key = arg[1:]
                if i + 1 < len(parts) and not parts[i + 1].startswith("-"):
                    args[key] = parts[i + 1]
                    i += 2
                else:
                    args[key] = True
                    i += 1
            else:
                i += 1
        return {"tool_name": tool_name, "arguments": args}

    def _dispatch_catalog_command(self, entry, arg: str):
        """根据目录条目分发命令执行."""
        name = entry.name

        # ── 无参数命令，缺少参数时提示 ──
        if name == "weather":
            self._tool_weather(arg or "北京")
        elif name == "encrypt":
            if arg:
                self._tool_encrypt(arg)
            else:
                self._append_chat(f"用法: {entry.usage}\n示例: {entry.example}", "system")
        elif name == "decrypt":
            if arg:
                self._tool_decrypt(arg)
            else:
                self._append_chat(f"用法: {entry.usage}\n示例: {entry.example}", "system")
        elif name == "translate":
            if arg:
                self._tool_translate(arg)
            else:
                self._append_chat(f"用法: {entry.usage}\n示例: {entry.example}", "system")
        elif name == "performance":
            if arg:
                mode = arg.lower()
                if self.command_callback:
                    self.command_callback("text", f"/performance {mode}")
                self._append_chat(f"性能模式切换请求: {mode}", "system")
            else:
                self._append_chat(f"用法: /performance <high|eco|normal>\n{entry.detail}", "system")
        elif name == "focus":
            duration = int(arg) if arg else 25
            if self.command_callback:
                self.command_callback("text", f"/focus {duration}")
            self._append_chat(f"专注模式已启动 ({duration} 分钟)", "system")
        elif name == "focus-stop":
            if self.command_callback:
                self.command_callback("text", "/focus-stop")
            self._append_chat("专注模式已停止", "system")
        elif name == "dream":
            if self.command_callback:
                self.command_callback("text", "/dream")
            self._append_chat("正在启动做梦引擎...", "system")
        elif name == "clear":
            self._on_clear_chat(None)
        elif name == "status":
            self._show_status()
        elif name == "kairos":
            self._show_kairos()
        elif name == "tasks":
            self._set_view("tasks")
        elif name == "team":
            self._append_chat("团队成员列表 (需 Butler 运行时)", "system")
        elif name == "profile":
            self._append_chat("用户画像 (需 Butler 运行时)", "system")
        elif name == "memory":
            self._set_view("memory")
        elif name == "doctor":
            self._tool_doctor()
        elif name in ("exit", "quit", "q"):
            self.exit()
        else:
            # 工具类命令 → 走 _try_tool_command
            tool_handled = self._try_tool_command(f"/{name} {arg}".strip())
            if not tool_handled:
                self._append_chat(
                    f"命令 /{name} 已注册但暂未实现 TUI 快捷调用，请使用 /help {name} 查看替代方式",
                    "system",
                )

    def _execute_tool(self, tool_name: str, params: dict):
        """执行指定工具."""
        try:
            if tool_name == "crawl_url":
                from package.network.crawler import run as crawl_run

                url = params.get("url", "")
                self._append_chat(f"正在爬取: {url}", "system")
                crawl_run(url=url)
                self._append_chat("✅ 爬取完成", "ok")

            elif tool_name == "crawl_query":
                from package.network.crawler import run as crawl_run

                query = params.get("query", "")
                crawl_run(search_query=query)
                self._append_chat("✅ 搜索爬取完成", "ok")

            elif tool_name == "email":
                from package.network.e_mail import EmailAssistant

                assistant = EmailAssistant()
                action = params.get("action", "receive")
                if action == "send":
                    to = params.get("to", "")
                    subject = params.get("subject", "")
                    body = params.get("body", "")
                    if not to or not subject:
                        self._append_chat("❌ 发送邮件需要收件人和主题", "error")
                    else:
                        assistant.send_email(subject, body, to)
                        self._append_chat("✅ 邮件已发送", "ok")
                else:
                    emails = assistant.fetch_unread_emails()
                    assistant.display_emails(emails)
                    self._append_chat(f"收到 {len(emails)} 封邮件", "ok")

            elif tool_name == "img_search":
                from package.network.image_search_tool import run as img_run

                query = params.get("query", "")
                img_run(query=query)
                self._append_chat("✅ 图片搜索完成", "ok")

            elif tool_name == "weather":
                self._tool_weather(params.get("city", ""))

            elif tool_name == "translate":
                self._tool_translate(params.get("text", ""))

            elif tool_name == "encrypt":
                self._tool_encrypt(params.get("path", ""))

            elif tool_name == "decrypt":
                self._tool_decrypt(params.get("path", ""))

            elif tool_name == "audit_security":
                from butler.core.sec_utils.audit import run_security_audit

                result = run_security_audit()
                self._append_chat(str(result), "ai")

            elif tool_name == "audit_dir":
                from package.core_utils.system_executor_tool import run as audit_run

                path = params.get("path", "")
                audit_run(dir=path)
                self._append_chat("✅ 目录审计完成", "ok")

            elif tool_name == "convert":
                from package.document.file_converter import run as conv_run

                inp = params.get("input", "")
                out = params.get("output", "")
                conv_run(input_file=inp, output_file=out)
                self._append_chat("✅ 文件转换完成", "ok")

            elif tool_name == "file":
                from package.file_system.file_manager import FileManager

                fm = FileManager()
                op = params.get("op", "list")
                path = params.get("path", "")
                content = params.get("content", "")
                if op == "create":
                    success, msg = fm.create_file(path, content)
                    self._append_chat(msg, "ok" if success else "error")
                elif op == "read":
                    success, c = fm.read_file(path)
                    self._append_chat(c if success else f"❌ {c}", "ai" if success else "error")
                elif op == "delete":
                    success, msg = fm.delete_file(path)
                    self._append_chat(msg, "ok" if success else "error")
                elif op == "list":
                    success, items = fm.list_directory(path)
                    if success:
                        self._append_chat(
                            f" {path}:\n" + "\n".join(f"  - {i}" for i in items), "ai"
                        )
                    else:
                        self._append_chat(f"❌ {items}", "error")

            elif tool_name == "monitor":
                from package.core_utils.health_monitor import run as monitor_run

                monitor_run()
                self._append_chat("✅ 系统监控完成", "ok")

            elif tool_name == "dependency":
                from package.core_utils.dependency_manager import run as dep_run

                op = params.get("op", "install")
                pkg = params.get("package", "")
                result = dep_run(command=op, package=pkg)
                self._append_chat(str(result), "ai")

            elif tool_name == "doctor":
                self._tool_doctor()

            elif tool_name == "skills_list":
                from butler.core.skill_manager import SkillManager

                try:
                    sm = SkillManager()
                    sm.load_skills()
                    text = "已加载技能:\n"
                    for sid, manifest in sm.manifests.items():
                        text += f"  - {sid}: {manifest.get('description', 'N/A')}\n"
                    self._append_chat(text, "ai")
                except Exception as e:
                    self._append_chat(f"❌ 技能列表加载失败: {e}", "error")

            elif tool_name == "tool_list":
                try:
                    from butler.core.tool_bridge import list_tools

                    tools = list_tools()
                    text = " Butler 辅助工具:\n"
                    text += "═" * 40 + "\n"
                    always = [t for t in tools if t["permission_level"] == "always_allow"]
                    confirm = [t for t in tools if t["permission_level"] == "require_confirm"]
                    if always:
                        text += f"\n   自动执行 ({len(always)} 个):\n"
                        for t in always:
                            ro = "" if t.get("is_read_only") else "  "
                            ds = "" if t.get("is_destructive") else "  "
                            text += f"  {ro}{ds} {t['name']:<20} {t['description'][:50]}\n"
                    if confirm:
                        text += f"\n   需确认 ({len(confirm)} 个):\n"
                        for t in confirm:
                            ro = "" if t.get("is_read_only") else "  "
                            ds = "" if t.get("is_destructive") else "  "
                            text += f"  {ro}{ds} {t['name']:<20} {t['description'][:50]}\n"
                    text += f"\n  TOTAL {len(tools)} | 只读 {len([t for t in tools if t.get('is_read_only')])} | 破坏性 {len([t for t in tools if t.get('is_destructive')])}"
                    self._append_chat(text, "ai")
                except Exception as e:
                    self._append_chat(f"❌ 工具列表加载失败: {e}", "error")

            elif tool_name == "tool_run":
                tool_name = params.get("tool_name", "")
                tool_args = params.get("arguments", {})
                if not tool_name:
                    self._append_chat("用法: /tool_run <工具名> [--key value ...]", "system")
                    self._append_chat("示例: /tool_run read --path config.yaml", "system")
                    return
                try:
                    from butler.core.tool_bridge import ToolContext

                    ctx = ToolContext()
                    result = ctx.execute(tool_name, **tool_args)
                    if result.get("success"):
                        content = result.get("content", "")
                        self._append_chat(f"✅ {tool_name} 执行成功:\n{content[:3000]}", "ai")
                    else:
                        self._append_chat(
                            f"❌ {tool_name} 执行失败: {result.get('error', 'Unknown')}", "error"
                        )
                except Exception as e:
                    self._append_chat(f"❌ 工具执行异常: {e}", "error")

            elif tool_name == "tool_info":
                tool_name = params.get("tool_name", "")
                if not tool_name:
                    self._append_chat("用法: /tool_info <工具名>", "system")
                    return
                try:
                    from butler.core.tool_bridge import ToolContext

                    ctx = ToolContext()
                    info = ctx.info(tool_name)
                    if info:
                        text = f"工具详情: {tool_name}\n"
                        text += "─" * 40 + "\n"
                        text += f"名称:       {info['name']}\n"
                        text += f"描述:       {info['description']}\n"
                        text += f"权限:       {info['permission_level']}\n"
                        text += f"只读:       {'是' if info['is_read_only'] else '否'}\n"
                        text += f"破坏性:     {'是' if info['is_destructive'] else '否'}\n"
                        text += f"并发安全:   {'是' if info['is_concurrency_safe'] else '否'}\n"
                        schema = info.get("parameters_schema", {})
                        if schema and schema.get("properties"):
                            text += "\n  参数定义:\n"
                            required = schema.get("required", [])
                            for pname, pdef in schema["properties"].items():
                                req = " (必填)" if pname in required else ""
                                ptype = pdef.get("type", "string")
                                desc = pdef.get("description", "")
                                text += f"    - {pname} [{ptype}]{req}\n      {desc}\n"
                        self._append_chat(text, "ai")
                    else:
                        self._append_chat(f"❌ 工具 '{tool_name}' 未找到", "error")
                except Exception as e:
                    self._append_chat(f"❌ 获取工具信息失败: {e}", "error")

            # ── 技能执行 (无 AI 可用) ──
            elif tool_name == "skill_markitdown":
                from butler.core.capabilities import capability_registry

                path = params.get("path") or params.get("input") or params.get("file") or ""
                if not path:
                    self._append_chat("用法: /markitdown <文件路径>", "system")
                    return
                self._append_chat(f"转换文件为 Markdown: {path}", "system")
                result = capability_registry.execute("documents", "markdown", {"path": path})
                text = self._capability_result_text(result)
                self._append_chat(text[:5000] if len(text) > 5000 else text, "ai")

            elif tool_name == "skill_docx":
                from butler.core.capabilities import capability_registry

                action = params.get("action", "read")
                result = capability_registry.execute("documents", f"docx_{action}", params)
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_pdf":
                from butler.core.capabilities import capability_registry

                action = params.get("action", "extract_text")
                result = capability_registry.execute("documents", action, params)
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_archive":
                from butler.core.capabilities import capability_registry

                action = params.get("action", "list_contents")
                archive_action = {
                    "compress": "archive",
                    "zip": "archive",
                    "extract": "extract",
                    "unzip": "extract",
                    "preview": "preview_archive",
                }.get(action, "list_archive")
                result = capability_registry.execute("system", archive_action, params)
                if action == "preview":
                    self._append_chat(self._format_archive_preview(result), "ai")
                else:
                    self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_uninstaller":
                from butler.core.capabilities import capability_registry

                action = params.get("action", "list")
                result = capability_registry.execute("system", action, params)
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_sys_clean":
                from butler.core.capabilities import capability_registry

                action = params.get("action", "help")
                if action == "track":
                    result = capability_registry.execute("system", "track", params)
                    self._append_chat(
                        f"开始追踪安装变更: {self._capability_result_text(result)}", "system"
                    )
                elif action == "clean":
                    result = capability_registry.execute("system", "stop_track", params)
                    self._append_chat(f"清理结果: {self._capability_result_text(result)}", "ai")
                else:
                    self._append_chat("用法: /sys_clean [track | clean]", "system")

            elif tool_name == "skill_media_scan":
                from butler.core.capabilities import capability_registry

                result = capability_registry.execute("media", "scan", {"kind": "media"})
                library = result.get("library", []) if isinstance(result, dict) else []
                if library:
                    audio_files = [f for f in library if f.get("type") == "audio"]
                    image_files = [f for f in library if f.get("type") == "image"]
                    self._append_chat(
                        f"扫描完成: {len(audio_files)} 个音频, {len(image_files)} 张图片\n"
                        f"前 10 个文件:\n"
                        + "\n".join(f"  - {f.get('name', '?')}" for f in library[:10]),
                        "ai",
                    )
                else:
                    self._append_chat("未找到媒体文件", "system")

            elif tool_name == "skill_storage_hub":
                from butler.core.capabilities import capability_registry

                action = params.get("action", "list")
                if action == "list":
                    result = capability_registry.execute("system", "storage", {})
                    drives = result.get("drives", []) if isinstance(result, dict) else []
                    if drives:
                        lines = ["已配置云盘:"]
                        for d in drives:
                            lines.append(f"  - {d.get('name', '?')} ({d.get('type', '?')})")
                        self._append_chat("\n".join(lines), "ai")
                    else:
                        self._append_chat("未配置云盘适配器", "system")
                else:
                    self._append_chat(f"云盘操作: {action} (详细操作请使用 CLI)", "system")

            elif tool_name == "skill_clip_magic":
                from skills.builtin.skill_clip_magic.clip_analyzer import handle_request

                result = handle_request("run")
                self._append_chat(f" {result}", "ok")

            elif tool_name == "skill_sec_scan":
                from butler.core.capabilities import capability_registry

                target = params.get("target", "127.0.0.1")
                self._append_chat(f" SYN 扫描目标: {target}", "system")
                result = capability_registry.execute("system", "sec_scan", {"target": target})
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_web_sec_test":
                from butler.core.capabilities import capability_registry

                target = params.get("target", "")
                mode = params.get("mode", "full")
                if not target:
                    self._append_chat("用法: /web_sec_test <目标URL>", "system")
                    return
                self._append_chat(f" Web 安全测试: {target} (模式: {mode})", "system")
                result = capability_registry.execute(
                    "system",
                    "audit",
                    {"module": "web", "target": target, "mode": mode, "op": "test"},
                )
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_format_convert":
                from butler.core.capabilities import capability_registry

                inp = params.get("input", "")
                to_fmt = params.get("to_fmt", "docx")
                if not inp:
                    self._append_chat("用法: /format_convert <输入文件> | <输出格式>", "system")
                    return
                from_fmt = params.get("from") or inp.rsplit(".", 1)[-1] or "MD"
                self._append_chat(f"格式转换: {inp} → {to_fmt}", "system")
                result = capability_registry.execute(
                    "documents", "convert", {"input": inp, "from": from_fmt, "to": to_fmt}
                )
                self._append_chat(self._capability_result_text(result), "ai")

            # ── 技能控制 (停止/状态) ──
            elif tool_name == "skill_stop":
                skill_name = params.get("skill", "").strip()
                if not skill_name:
                    self._append_chat(
                        "用法: /skill_stop <技能名>\n支持: clip_magic, focus, pixel_pet", "system"
                    )
                    return
                self._append_chat(f"⏹ 停止技能: {skill_name}", "system")
                try:
                    if skill_name in ("clip_magic", "clipmagic"):
                        from skills.builtin.skill_clip_magic.clip_analyzer import (
                            handle_request as clip_handler,
                        )

                        result = clip_handler("stop")
                    elif skill_name in ("focus", "focus_mode"):
                        if self.command_callback:
                            self.command_callback("text", "/focus-stop")
                        result = "专注模式已停止"
                    elif skill_name in ("pixel_pet", "pixelpet"):
                        result = "Pixel Pet 可通过关闭窗口停止"
                    else:
                        result = f"未知技能: {skill_name}"
                    self._append_chat(str(result), "ok")
                except Exception as e:
                    self._append_chat(f"❌ 停止失败: {e}", "error")

            elif tool_name == "skill_status":
                skill_name = params.get("skill", "").strip()
                if not skill_name:
                    # 列出所有后台技能状态
                    lines = ["后台技能状态:"]
                    try:
                        from skills.builtin.skill_clip_magic.clip_analyzer import (
                            handle_request as clip_handler,
                        )

                        lines.append(f"  ClipMagic: {clip_handler('status')}")
                    except Exception:
                        lines.append("  ClipMagic: (无法查询)")
                    lines.append("  Focus: (需完整运行时)")
                    lines.append("  PixelPet: (需查看进程)")
                    self._append_chat("\n".join(lines), "ai")
                else:
                    try:
                        if skill_name in ("clip_magic", "clipmagic"):
                            from skills.builtin.skill_clip_magic.clip_analyzer import (
                                handle_request as clip_handler,
                            )

                            result = clip_handler("status")
                        else:
                            result = f"未知技能: {skill_name}"
                        self._append_chat(str(result), "ai")
                    except Exception as e:
                        self._append_chat(f"❌ 查询失败: {e}", "error")

            elif tool_name == "skill_clip_history":
                from skills.builtin.skill_clip_magic.clip_analyzer import (
                    handle_request as clip_handler,
                )

                result = clip_handler("history")
                self._append_chat(str(result), "ai")

            # ── 卸载子操作 ──
            elif tool_name == "skill_uninstall_scan":
                from butler.core.capabilities import capability_registry

                name = params.get("name", "").strip()
                if not name:
                    self._append_chat("用法: /uninstall_scan <软件名>", "system")
                    return
                self._append_chat(f"扫描 {name} 的残留文件...", "system")
                result = capability_registry.execute("system", "scan_leftovers", {"name": name})
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_uninstall_do":
                from butler.core.capabilities import capability_registry

                name = params.get("name", "").strip()
                if not name:
                    self._append_chat("用法: /uninstall_do <软件名> [| dry_run]", "system")
                    return
                dry_run = params.get("dry_run", "true")
                dry_run = dry_run != "false"
                self._append_chat(f"深度卸载 {name} (dry_run={dry_run})...", "system")
                result = capability_registry.execute(
                    "system", "uninstall", {"name": name, "dry_run": dry_run}
                )
                self._append_chat(self._capability_result_text(result), "ai")

            # ── 垃圾清理子操作 ──
            elif tool_name == "skill_junk_scan":
                from butler.core.capabilities import capability_registry

                self._append_chat("扫描系统垃圾文件...", "system")
                result = capability_registry.execute("system", "scan_junk", {})
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_junk_clean":
                from butler.core.capabilities import capability_registry

                dry_run = params.get("dry_run", "true")
                dry_run = dry_run != "false"
                self._append_chat(f"清理垃圾文件 (dry_run={dry_run})...", "system")
                result = capability_registry.execute("system", "clean_junk", {"dry_run": dry_run})
                self._append_chat(self._capability_result_text(result), "ai")

            # ── 系统信息子操作 ──
            elif tool_name == "skill_sys_info":
                from butler.core.capabilities import capability_registry

                self._append_chat("获取系统信息...", "system")
                result = capability_registry.execute("system", "system_info", {})
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_top_procs":
                from butler.core.capabilities import capability_registry

                sort_by = params.get("sort_by", "cpu") or "cpu"
                self._append_chat(f" Top 进程 (按 {sort_by} 排序)...", "system")
                result = capability_registry.execute(
                    "system", "top_processes", {"sort_by": sort_by}
                )
                self._append_chat(self._capability_result_text(result), "ai")

            # ── 云盘子操作 ──
            elif tool_name == "skill_cloud_list":
                from butler.core.capabilities import capability_registry

                drive = params.get("drive", "")
                path = params.get("path", "/")
                if not drive:
                    self._append_chat("用法: /cloud_list <云盘ID> [| 路径]", "system")
                    return
                result = capability_registry.execute(
                    "system", "list_files", {"drive": drive, "path": path}
                )
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_cloud_search":
                from butler.core.capabilities import capability_registry

                query = params.get("query", "")
                if not query:
                    self._append_chat("用法: /cloud_search <关键词>", "system")
                    return
                self._append_chat(f"搜索云盘文件: {query}", "system")
                result = capability_registry.execute("system", "search_files", {"query": query})
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_cloud_transfer":
                from butler.core.capabilities import capability_registry

                src = params.get("src_drive", "")
                dst = params.get("dst_drive", "")
                fname = params.get("file_name", "")
                if not src or not dst or not fname:
                    self._append_chat(
                        "用法: /cloud_transfer <源盘> | <目标盘> | <文件名>", "system"
                    )
                    return
                self._append_chat(f"传输 {fname}: {src} → {dst}", "system")
                result = capability_registry.execute(
                    "system",
                    "transfer",
                    {
                        "src_drive": src,
                        "dst_drive": dst,
                        "file_name": fname,
                        "source_path": params.get("source_path", "/"),
                        "dst_path": params.get("dst_path", "/"),
                    },
                )
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_cloud_status":
                from butler.core.capabilities import capability_registry

                task_id = params.get("task_id", "")
                if not task_id:
                    self._append_chat("用法: /cloud_status <任务ID>", "system")
                    return
                result = capability_registry.execute(
                    "system", "transfer_status", {"task_id": task_id}
                )
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_cloud_duplicates":
                from butler.core.capabilities import capability_registry

                self._append_chat("查找重复文件...", "system")
                result = capability_registry.execute("system", "duplicates", {})
                self._append_chat(self._capability_result_text(result), "ai")

            # ── 安装追踪子操作 ──
            elif tool_name == "skill_track_start":
                from butler.core.capabilities import capability_registry

                self._append_chat("捕获安装前快照...", "system")
                result = capability_registry.execute("system", "track", {})
                self._append_chat(self._capability_result_text(result), "system")

            elif tool_name == "skill_track_stop":
                from butler.core.capabilities import capability_registry

                self._append_chat("捕获安装后快照并生成差异...", "system")
                result = capability_registry.execute("system", "stop_track", {})
                self._append_chat(self._capability_result_text(result), "ai")

            elif tool_name == "skill_track_clean":
                from butler.core.capabilities import capability_registry

                self._append_chat("执行残留清理...", "system")
                result = capability_registry.execute("system", "execute_clean", {})
                self._append_chat(self._capability_result_text(result), "ai")

            else:
                self._append_chat(f"未知工具: {tool_name}", "error")

        except Exception as e:
            self._append_chat(f"❌ 工具执行异常: {e}", "error")

    def _tool_weather(self, city: str):
        self._append_chat(f"查询天气: {city}", "system")
        try:
            from package.network.weather import get_weather_from_web

            res = get_weather_from_web(city)
            if res:
                msg = f" {city} 天气:\n"
                for k, v in res.items():
                    msg += f"  {k}: {v}\n"
                self._append_chat(msg, "ai")
            else:
                self._append_chat("❌ 无法获取天气信息", "error")
        except Exception as e:
            self._append_chat(f"❌ 天气查询失败: {e}", "error")

    def _tool_encrypt(self, path: str):
        self._append_chat(f"加密文件: {path}", "system")
        try:
            import getpass

            from package.security.encrypt import DualLayerEncryptor

            core_code = getpass.getpass("请输入 6 位核心码: ")
            result = DualLayerEncryptor().encrypt_file(path, core_code)
            self._append_chat(f"✅ 加密成功: {result}", "ok")
        except Exception as e:
            self._append_chat(f"❌ 加密失败: {e}", "error")

    def _tool_decrypt(self, path: str):
        self._append_chat(f"解密文件: {path}", "system")
        try:
            import getpass

            from package.security.encrypt import DualLayerEncryptor

            core_code = getpass.getpass("请输入 6 位核心码: ")
            result = DualLayerEncryptor().decrypt_file(path, core_code)
            self._append_chat(f"✅ 解密成功: {result}", "ok")
        except Exception as e:
            self._append_chat(f"❌ 解密失败: {e}", "error")

    def _tool_translate(self, text: str):
        self._append_chat(f"翻译: {text}", "system")
        try:
            from package.document.translators import translate_text

            result = translate_text(text)
            self._append_chat(f"翻译结果: {result}", "ai")
        except Exception as e:
            self._append_chat(f"❌ 翻译失败: {e}", "error")

    def _tool_doctor(self):
        self._append_chat("运行系统诊断...", "system")
        try:
            import sys
            from io import StringIO

            from butler.cli.doctor_cmd import run_doctor

            old_stdout = sys.stdout
            sys.stdout = StringIO()
            run_doctor()
            output = sys.stdout.getvalue()
            sys.stdout = old_stdout
            self._append_chat(output, "ai")
        except Exception as e:
            self._append_chat(f"❌ 诊断失败: {e}", "error")
