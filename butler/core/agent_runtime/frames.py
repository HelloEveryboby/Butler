"""把一帧原始截图变成模型真的能「看见」的图。

L3 的前提是模型能看见屏幕。但一张 1920×1080 的 PNG base64 之后往往超过
1 MB，每轮都塞进去既贵又慢，还可能撞上接口的图片体积上限。

这里做三件事，顺序固定：

1. **限宽**：超过 ``max_width`` 就等比缩小。1280 宽对读按钮文字、认图标足够，
   再大只是多烧 token。
2. **限体积**：优先 PNG（文字边缘锐利，模型认字更准）；PNG 太大才退到 JPEG，
   并逐档降质量，直到进预算。
3. **如实回报**：缩放比例、最终体积、用了什么格式都要带出来。模型给的坐标是
   按这张图算的，如果不告诉它这张图被缩过，换算就会默默错位。
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass

MAX_WIDTH = 1280
MAX_BYTES = 900_000


@dataclass
class ModelImage:
    """一张可以直接塞进多模态消息的图。"""

    data: str
    width: int
    height: int
    mime: str
    size: int
    source_width: int
    source_height: int

    @property
    def resized(self) -> bool:
        return (self.width, self.height) != (self.source_width, self.source_height)

    @property
    def kb(self) -> int:
        return self.size // 1024

    def describe(self) -> str:
        if self.resized:
            return (
                f"图 {self.width}×{self.height}（原图 {self.source_width}×{self.source_height}"
                f" 已等比缩放），{self.kb} KB {self.mime}"
            )
        return f"图 {self.width}×{self.height}，{self.kb} KB {self.mime}"


def _open(png: bytes):
    from PIL import Image

    img = Image.open(io.BytesIO(png))
    img.load()
    return img.convert("RGB")


def _to_b64(img, fmt: str, **kwargs) -> tuple[str, int, str]:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kwargs)
    raw = buf.getvalue()
    mime = "image/jpeg" if fmt == "JPEG" else "image/png"
    return base64.b64encode(raw).decode("ascii"), len(raw), mime


def encode_for_model(
    png: bytes | None,
    *,
    max_width: int = MAX_WIDTH,
    max_bytes: int = MAX_BYTES,
) -> ModelImage | None:
    """编码一帧截图。拿不到图或解不开就返回 None —— 调用方要如实报失败。"""
    if not png:
        return None
    try:
        img = _open(png)
    except Exception:  # noqa: BLE001 - 坏图不是错误，是「没有图」
        return None

    src_w, src_h = img.size
    if src_w <= 0 or src_h <= 0:
        return None

    if src_w > max_width:
        ratio = max_width / src_w
        img = img.resize((max_width, max(1, int(round(src_h * ratio)))), _lanczos())

    try:
        data, size, mime = _to_b64(img, "PNG", optimize=True)
    except Exception:  # noqa: BLE001 - PNG 失败就直接走 JPEG 分支
        data, size, mime = "", 1 << 62, "image/png"

    if size > max_bytes:
        for quality in (85, 70, 60):
            try:
                data, size, mime = _to_b64(img, "JPEG", quality=quality)
            except Exception:  # noqa: BLE001
                continue
            if size <= max_bytes:
                break

    if not data:
        return None

    return ModelImage(
        data=data,
        width=img.size[0],
        height=img.size[1],
        mime=mime,
        size=size,
        source_width=src_w,
        source_height=src_h,
    )


def _lanczos():
    from PIL import Image

    return Image.Resampling.LANCZOS


def encode_shrunk(png: bytes | None, width: int) -> ModelImage | None:
    """按指定宽度重新编码，用于「动作后附图」这种需要更小体积的场合。"""
    return encode_for_model(png, max_width=max(320, width))
