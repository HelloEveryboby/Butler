import logging
from pathlib import Path

# I like Mi Jingzi.

# Project Root: /Butler/
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Core Directories
BUTLER_DIR = PROJECT_ROOT / "butler"
PACKAGE_DIR = PROJECT_ROOT / "package"
# Backwards-compatible: keep PLUGIN_DIR for old scripts but point to skills
SKILLS_DIR = PROJECT_ROOT / "skills"
PLUGIN_DIR = SKILLS_DIR  # legacy alias

# Subdirectories for skills: 统一在 skills/ 下分内置与别人写的两类
BUILTIN_SKILLS_DIR = SKILLS_DIR / "builtin"
CORE_PLUGINS_DIR = BUILTIN_SKILLS_DIR / "core_plugins"
THIRD_PARTY_DIR = SKILLS_DIR / "third_party"

DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = PROJECT_ROOT / "config"
LOGS_DIR = PROJECT_ROOT / "logs"
ASSETS_DIR = PROJECT_ROOT / "assets"
DOCS_DIR = PROJECT_ROOT / "docs"
PROGRAMS_DIR = PROJECT_ROOT / "programs"

# Data Subdirectories
AUDIT_LOGS_DIR = DATA_DIR / "audit_logs"
BUTLER_MEMORY_DIR = DATA_DIR / "butler_memory"
MEMORY_DB = BUTLER_MEMORY_DIR / "long_memory.db"  # 记忆数据库唯一路径
TEAM_DIR = DATA_DIR / "team"
INBOX_DIR = TEAM_DIR / "inbox"
NOTIFICATIONS_DB = DATA_DIR / "notifications.db"
SCHEDULED_TASKS_JSON = DATA_DIR / "scheduled_tasks.json"
# 新版调度器：任务定义 + 每次运行记录（替代只有间隔秒数的 JSON）
SCHEDULED_TASKS_DB = DATA_DIR / "scheduled_tasks.db"

# Config Files
SYSTEM_CONFIG_YAML = CONFIG_DIR / "config.yaml"
SYSTEM_CONFIG_JSON = CONFIG_DIR / "system_config.json"  # Legacy
SKILLS_LOCK_JSON = PROJECT_ROOT / "skills-lock.json"

# Ensure essential directories exist (defensive)
for _dir in [
    DATA_DIR,
    CONFIG_DIR,
    LOGS_DIR,
    AUDIT_LOGS_DIR,
    SKILLS_DIR,
    BUILTIN_SKILLS_DIR,
    CORE_PLUGINS_DIR,
    THIRD_PARTY_DIR,
]:
    try:
        _dir.mkdir(parents=True, exist_ok=True)
        logging.getLogger(__name__).info(f"[Constants] Ensured directory exists: {_dir}")
    except Exception as exc:
        logging.getLogger(__name__).warning(f"[Constants] 创建目录失败 {_dir}: {exc}")


def resolve_path(relative_path: str) -> Path:
    """Resolves a relative path against the project root."""
    return PROJECT_ROOT / relative_path
