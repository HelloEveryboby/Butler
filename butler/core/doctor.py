import os
import socket
import sqlite3
import sys
from pathlib import Path

from butler.core.config_model import PROVIDER_DEFAULTS, PROVIDER_KEY_PATHS
from package.core_utils.config_loader import config_loader


def _is_configured_key(value):
    return bool(value) and "YOUR_" not in str(value) and "PLACEHOLDER" not in str(value)


def find_available_port(host, preferred_port, attempts=20):
    """返回已用 bind 验证过的可用端口；找不到时返回 None。"""
    for port in range(int(preferred_port) + 1, int(preferred_port) + attempts + 1):
        if port > 65535:
            break
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind((host, port))
            return port
        except OSError:
            continue
    return None


def _port_is_available(host, port):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((host, int(port)))
        return True
    except OSError:
        return False


def _persist_port(project_root, port):
    """只更新项目内 .env 的 BUTLER_API_PORT，保留其他配置。"""
    env_path = project_root / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    setting = f"BUTLER_API_PORT={port}"
    for index, line in enumerate(lines):
        if line.startswith("BUTLER_API_PORT="):
            lines[index] = setting
            break
    else:
        if lines and lines[-1]:
            lines.append("")
        lines.extend(["# butler doctor --fix 自动选择的可用端口", setting])
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return env_path


def _check_provider_key(suggestions):
    provider = os.getenv("AI_PROVIDER") or config_loader.get("api.provider") or "deepseek"
    provider = str(provider).lower()
    defaults = PROVIDER_DEFAULTS.get(provider, PROVIDER_DEFAULTS["deepseek"])
    key_env = defaults["key_env"]
    config_path, _env_name, field = PROVIDER_KEY_PATHS.get(provider, PROVIDER_KEY_PATHS["deepseek"])
    key = os.getenv(key_env) or config_loader.get(config_path) or config_loader.get(f"api.{field}")

    print(f"[*] AI Provider: {provider}")
    if provider == "ollama":
        print("✓ 本地 Ollama 无需云端 API Key；请确认本地模型服务已启动")
        return
    if _is_configured_key(key):
        print(f"✓ {key_env} Configured")
        return

    print(f"❌ {key_env} 缺失或仍是占位符")
    if provider == "deepseek":
        print("   获取地址: https://platform.deepseek.com/api_keys")
        print("   .env 格式示例: DEEPSEEK_API_KEY=sk-在此替换为你的真实密钥")
    suggestions.append(
        f"配置 {defaults['display_name']} 密钥: 运行 butler init；"
        f"也可在 .env 填入 {key_env}（不要把真实密钥提交到 Git）"
    )


def _check_runtime_storage(project_root, suggestions):
    """保留 v2 数据表和技能包目录检查，统一 Doctor 输出入口。"""
    db_path = project_root / "butler" / "data" / "system_data" / "long_memory.db"
    if not db_path.exists():
        print("⚠ long_memory.db 尚未初始化（butler start 会自动创建）")
        return
    try:
        with sqlite3.connect(str(db_path)) as conn:
            tables = {
                row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table';")
            }
        required = {"users", "tasks", "packages", "memory"}
        missing = sorted(required - tables)
        if missing:
            print(f"⚠ 缺失数据表: {', '.join(missing)}")
            suggestions.append("数据表缺失: 运行 butler start 自动执行数据库迁移")
        else:
            print("✓ v2 关键数据表完整")
    except sqlite3.Error as exc:
        print(f"❌ 数据表检查失败: {exc}")
        suggestions.append(
            "数据表异常: 先备份 butler/data/system_data/，再运行 butler start 重试迁移"
        )


def run_doctor(fix=False, host=None, port=None):
    """执行诊断；fix 仅处理目录创建和端口冲突这类安全修复。"""
    print("=== Butler Guided Doctor ===")
    suggestions = []
    project_root = Path(__file__).resolve().parent.parent.parent

    version_str = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info.major == 3 and sys.version_info.minor in [10, 11]:
        print(f"✓ Python {version_str} (Recommended)")
    elif sys.version_info.major == 3 and sys.version_info.minor >= 12:
        print(f"⚠ Python {version_str}（推荐 3.10/3.11；高版本可能缺少依赖 wheel）")
    else:
        print(f"❌ Python {version_str}（需要 Python 3.10 或 3.11）")
        suggestions.append(
            "切换到 Python 3.10/3.11: python -m package.dependency_manager install_all"
        )

    packages_to_check = {
        "pydantic": "pydantic",
        "yaml": "PyYAML",
        "cryptography": "cryptography",
        "fastapi": "fastapi",
        "uvicorn": "uvicorn",
        "websockets": "websockets",
        "requests": "requests",
        "watchdog": "watchdog",
        "redis": "redis",
    }
    missing_packages = []
    for module_name, package_name in packages_to_check.items():
        try:
            __import__(module_name)
        except ImportError:
            missing_packages.append(package_name)
    if missing_packages:
        print(f"❌ 缺失依赖: {', '.join(missing_packages)}")
        suggestions.append("补齐依赖: python -m package.dependency_manager install_all")
    else:
        print("✓ Dependencies OK")

    _check_provider_key(suggestions)

    permission_ok = True
    for directory in [
        project_root / "config",
        project_root / "data",
        project_root / "lib_external",
    ]:
        test_file = directory / f".doctor_permission_{os.getpid()}"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            test_file.touch()
            test_file.unlink()
            if directory.name == "lib_external":
                print("✓ 便携依赖目录 lib_external 可写")
        except OSError as exc:
            permission_ok = False
            print(f"❌ 目录不可写: {directory} ({exc})")
            suggestions.append(f"修复目录属主/写权限后重试: {directory}")
    if permission_ok:
        print("✓ 本地目录权限正常")

    for db_path in [
        project_root / "butler" / "data" / "system_data" / "long_memory.db",
        project_root / "butler" / "data" / "system_data" / "secrets.db",
    ]:
        if not db_path.exists():
            continue
        try:
            with sqlite3.connect(str(db_path)) as conn:
                conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
            print(f"✓ {db_path.name} 可读取")
        except sqlite3.Error as exc:
            print(f"❌ 数据库异常 {db_path.name}: {exc}")
            suggestions.append(
                f"先备份 {db_path}，再通过 butler start 检查迁移；Doctor 不会自动删除数据"
            )
    _check_runtime_storage(project_root, suggestions)
    package_dir = project_root / "butler" / "data" / "installed_packages"
    if package_dir.is_dir():
        print("✓ 本地技能包目录可用")
    else:
        print("⚠ 本地技能包目录尚未创建（首次启动自动创建）")

    gateway = config_loader.get("api_gateway", {}) or {}
    check_host = host or os.getenv("BUTLER_API_HOST") or gateway.get("host") or "127.0.0.1"
    check_port = int(port or os.getenv("BUTLER_API_PORT") or gateway.get("port") or 5001)
    if _port_is_available(check_host, check_port):
        print(f"✓ API 端口可用: {check_host}:{check_port}")
    else:
        alternative = find_available_port(check_host, check_port)
        print(f"❌ API 端口不可用或已占用: {check_host}:{check_port}")
        if alternative is None:
            suggestions.append("改用其他端口: butler start --port <可用端口>")
        elif fix:
            env_path = _persist_port(project_root, alternative)
            print(f"✓ 已复查并写入可用端口 {alternative}: {env_path}")
            print(f"  重新启动: butler start --port {alternative}")
        else:
            print(f"  可用替代端口: {alternative}")
            suggestions.append(
                f"一键应用替代端口: butler doctor --fix --port {check_port}；"
                f"或直接启动: butler start --port {alternative}"
            )

    print("========================================")
    print("下一步建议:")
    if suggestions:
        for index, suggestion in enumerate(suggestions, 1):
            print(f"   {index}. {suggestion}")
    else:
        print("   一切就绪。运行 butler start 或 butler tui。")
    if not fix and any("一键应用替代端口" in item for item in suggestions):
        print("   修复后复查: butler doctor --fix")
    print("   遇到问题随时回来运行: butler doctor")


if __name__ == "__main__":
    run_doctor(fix="--fix" in sys.argv)
