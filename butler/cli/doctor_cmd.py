"""统一 Doctor 入口；实现位于 butler.core.doctor，供 CLI/TUI 复用。"""

from butler.core.doctor import run_doctor

__all__ = ["run_doctor"]
