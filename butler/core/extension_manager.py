import ast
import importlib.util
import os
import pathlib
import sys
from typing import Any

from butler.code_execution_manager import CodeExecutionManager
from butler.core.memory.PluginManager import PluginManager
from butler.data_storage import data_storage_manager
from package.core_utils.log_manager import LogManager

logger = LogManager.get_logger(__name__)


def _missing_top_level_imports(tree: ast.Module) -> str:
    """返回该模块顶层 import 里缺失的模块名（空字符串表示都齐）。"""
    for node in tree.body:
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # from .x import y —— 脱离包上下文必然失败
                return "relative-import"
            if node.module:
                names = [node.module.split(".")[0]]
        for name in names:
            if name in sys.stdlib_module_names:
                continue
            try:
                if importlib.util.find_spec(name) is None:
                    return name
            except (ImportError, ValueError):
                return name
    return ""


class _LazyPackage:
    """按需导入的包。

    扫描阶段只看 AST 里有没有 ``run``，真正 import 推迟到第一次使用，
    这样启动时不用把 package/ 下上百个脚本全执行一遍。
    """

    def __init__(self, name: str, path: str, doc_text: str = ""):
        self._name = name
        self._path = path
        self._module: Any = None
        self.doc_text = doc_text

    def _load(self):
        if self._module is None:
            spec = importlib.util.spec_from_file_location(self._name, self._path)
            if spec is None or spec.loader is None:
                raise ImportError(f"无法加载包 {self._name}（{self._path}）")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self._module = module
        return self._module

    def __getattr__(self, item: str):
        if item.startswith("_"):
            raise AttributeError(item)
        return getattr(self._load(), item)


class ExtensionManager:
    """
    统一管理插件、包和外部程序。
    """

    def __init__(self, plugin_dir="plugin", package_dir="package", programs_dir="programs"):
        self.plugin_manager = PluginManager(plugin_dir, data_storage_manager)
        self.code_execution_manager = CodeExecutionManager(programs_dir)
        self.package_dir = package_dir
        self.packages: dict[str, Any] = {}

        # 启动阶段只登记、不编译：多语言模块首次真正被调用时才构建，
        # 否则界面要等几十秒（Go/C++ 编译）才出现。
        self.scan_all(build_native=False)

    def scan_all(self, build_native=True):
        """扫描所有扩展类型。"""
        # PluginManager calls load_all_plugins in its __init__
        self.code_execution_manager.scan_and_register(build=build_native)
        self._scan_packages()

    def _scan_packages(self):
        """扫描包目录及其子目录中带有 run() 函数的简单 Python 脚本。"""
        if not os.path.exists(self.package_dir):
            logger.warning(f"Package directory '{self.package_dir}' not found.")
            return

        for root, dirs, files in os.walk(self.package_dir):
            # 忽略缓存/版本库/虚拟环境等无关目录
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", "node_modules", ".venv")]

            for filename in files:
                if not filename.endswith(".py") or filename == "__init__.py":
                    continue
                package_name = filename[:-3]
                package_path = os.path.join(root, filename)

                try:
                    # 只看 AST：有没有顶层 run()，顺手取模块 docstring。
                    # 不在这里 exec 模块，避免启动时把所有脚本跑一遍（可省数秒）。
                    tree = ast.parse(
                        pathlib.Path(package_path).read_text(encoding="utf-8", errors="ignore")
                    )
                except Exception as exc:
                    logger.debug(f"Skipping package {package_name}: 解析失败 {exc}")
                    continue

                has_run = any(
                    (isinstance(node, ast.FunctionDef) and node.name == "run")
                    or (
                        isinstance(node, ast.Assign)
                        and any(getattr(t, "id", "") == "run" for t in node.targets)
                    )
                    for node in tree.body
                )
                if not has_run:
                    continue

                # 顶层 import 有缺失依赖 / 相对导入的，直接跳过：
                # 这些包本来也跑不起来，报在工具列表里只会误导用户。
                missing = _missing_top_level_imports(tree)
                if missing:
                    logger.debug(f"Skipping package {package_name}: 缺少依赖 {missing}")
                    continue

                self.packages[package_name] = _LazyPackage(
                    package_name, package_path, ast.get_docstring(tree) or ""
                )
                logger.debug(f"Registered package: {package_name} from {package_path}")

    def get_all_tools(self) -> list[dict[str, Any]]:
        """
        为 LLM 返回统一的工具描述列表。
        """
        tools = []

        # 插件
        for name, plugin in self.plugin_manager.plugins.items():
            tools.append(
                {
                    "name": name,
                    "type": "plugin",
                    "description": f"插件: {name}。处理如下命令: {', '.join(plugin.get_commands())}",
                    "instance": plugin,
                }
            )

        # 外部程序
        for name, info in self.code_execution_manager.get_all_programs().items():
            tools.append(
                {
                    "name": name,
                    "type": "program",
                    "description": info.get("description", "外部程序。"),
                    "path": info["path"],
                }
            )

        # 包
        for name, module in self.packages.items():
            doc = getattr(module, "doc_text", None) or getattr(module, "__doc__", None)
            tools.append(
                {
                    "name": name,
                    "type": "package",
                    "description": doc if doc else "Python 包。",
                    "module": module,
                }
            )

        return tools

    def execute(self, name: str, *args, **kwargs) -> Any:
        """
        根据名称执行扩展。
        """
        # 尝试插件
        plugin = self.plugin_manager.get_plugin(name)
        if plugin:
            # 假设 plugin.run 期望 (command, args_dict)
            # 这可能需要调整以统一接口
            command = kwargs.get("command", name)
            return plugin.run(command, kwargs.get("args", {}))

        # 尝试包
        if name in self.packages:
            module = self.packages[name]
            return module.run(*args, **kwargs)

        # 尝试外部程序
        program = self.code_execution_manager.get_program(name)
        if program:
            success, output = self.code_execution_manager.execute_program(name, args)
            return output

        raise ValueError(f"Extension '{name}' not found.")


extension_manager = ExtensionManager()
