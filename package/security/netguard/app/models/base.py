"""公共 ORM 基类 + Mixin — 从 app.database 导入 Base 以保持单例"""

from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

# 再导出：各模型统一从 app.models.base 拿 Base，保证与 app.database 用的是同一个单例
from app.database import Base  # noqa: F401


class TimestampMixin:
    """统一 created_at 字段，由数据库生成"""

    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
