"""本地图像处理工具：由模型决定参数，实际像素编辑由 Pillow 执行。"""

import io
import json

from PIL import Image, ImageFilter, UnidentifiedImageError

MAX_SOURCE_PIXELS = 40_000_000
DEFAULT_SCALE = 2
MAX_SCALE = 4


def inspect_image(image_bytes: bytes) -> dict[str, object]:
    """读取图片基础信息，供模型判断处理参数。"""
    with Image.open(io.BytesIO(image_bytes)) as image:
        width, height = image.size
        return {
            "width": width,
            "height": height,
            "format": image.format or "unknown",
            "mode": image.mode,
            "megapixels": round(width * height / 1_000_000, 2),
        }


def parse_enhance_plan(output: str) -> dict[str, object]:
    """从模型输出中解析处理计划，失败时回退到默认参数。"""
    start = output.find("{")
    end = output.rfind("}")
    if start < 0 or end <= start:
        return {"scale": DEFAULT_SCALE, "sharpen": True}
    try:
        data = json.loads(output[start : end + 1])
    except ValueError:
        return {"scale": DEFAULT_SCALE, "sharpen": True}
    if not isinstance(data, dict):
        return {"scale": DEFAULT_SCALE, "sharpen": True}
    try:
        scale = int(data.get("scale", DEFAULT_SCALE))
    except (TypeError, ValueError):
        scale = DEFAULT_SCALE
    scale = max(2, min(MAX_SCALE, scale))
    sharpen = data.get("sharpen", True) is not False
    return {"scale": scale, "sharpen": sharpen}


def enhance_image(
    image_bytes: bytes,
    scale: int = DEFAULT_SCALE,
    sharpen: bool = True,
) -> tuple[bytes, int, int]:
    """使用 Lanczos 放大分辨率并可选锐化，统一输出 PNG。"""
    scale = max(2, min(MAX_SCALE, scale))
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            source.load()
            width, height = source.size
            if width * height > MAX_SOURCE_PIXELS:
                raise ValueError("图片尺寸过大，无法进行高清修复")
            target = source.resize(
                (width * scale, height * scale), Image.Resampling.LANCZOS
            )
            if sharpen:
                target = target.filter(
                    ImageFilter.UnsharpMask(radius=1.2, percent=110, threshold=3)
                )
            output = io.BytesIO()
            target.save(output, format="PNG", optimize=True)
            return output.getvalue(), target.width, target.height
    except UnidentifiedImageError as exc:
        raise ValueError("图片内容无法识别，请确认是有效的图片文件") from exc
