"""下载内核（主内）：Go 引擎 + TypeScript 协议层。

对外只暴露 :class:`MdxpClient`；aria2 那条"主外"链路仍在
``butler/core/network/download_manager``。
"""

from .client import MdxpClient, MdxpError, is_available

__all__ = ["MdxpClient", "MdxpError", "is_available"]
