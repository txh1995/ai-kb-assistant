"""RapidOCR 截图取字服务封装。"""

import base64
import io
from functools import lru_cache

from PIL import Image, ImageEnhance, ImageFilter
from rapidocr_onnxruntime import RapidOCR

MAX_PREPROCESS_PIXELS = 30_000_000


@lru_cache(maxsize=1)
def _engine() -> RapidOCR:
    """OCR 模型较大，进程内只加载一次。"""
    return RapidOCR()


def preprocess_image_bytes_with_scale(image_bytes: bytes) -> tuple[bytes, float]:
    """对截图做轻量预处理，返回 (处理后的字节, 放大倍数)，便于坐标换算回原图。"""
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            source.load()
            width, height = source.size
            if width <= 0 or height <= 0 or width * height > MAX_PREPROCESS_PIXELS:
                return image_bytes, 1.0
            if source.mode in ("RGBA", "LA", "P"):
                rgba = source.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            else:
                image = source.convert("RGB")
            scale = 1.0
            longest = max(width, height)
            if longest < 1400:
                scale = min(2.0, 1600 / longest)
            if scale > 1.05:
                resized_w = max(1, int(round(width * scale)))
                resized_h = max(1, int(round(height * scale)))
                image = image.resize((resized_w, resized_h), Image.Resampling.LANCZOS)
                scale = resized_w / width
            else:
                scale = 1.0
            image = ImageEnhance.Contrast(image).enhance(1.08)
            image = image.filter(ImageFilter.UnsharpMask(radius=1.1, percent=100, threshold=3))
            output = io.BytesIO()
            image.save(output, format="PNG")
            return output.getvalue(), scale
    except Exception:  # noqa: BLE001 - 预处理失败时退回原图
        return image_bytes, 1.0


def preprocess_image_bytes(image_bytes: bytes) -> bytes:
    """对截图做轻量预处理：小图放大、提升对比度并锐化，提高小字识别率。"""
    return preprocess_image_bytes_with_scale(image_bytes)[0]


def extract_lines(image_data_url: str) -> list[dict[str, object]]:
    """识别图片文字并返回每行文本、置信度与像素坐标框。"""
    encoded = image_data_url.split(",", 1)[1] if "," in image_data_url else image_data_url
    image_bytes, scale = preprocess_image_bytes_with_scale(base64.b64decode(encoded))
    result, _ = _engine()(image_bytes)
    lines: list[dict[str, object]] = []
    for item in result or []:
        if len(item) < 2:
            continue
        box = item[0] or []
        try:
            xs = [float(point[0]) / scale for point in box]
            ys = [float(point[1]) / scale for point in box]
        except (TypeError, ValueError, IndexError):
            continue
        if not xs or not ys:
            continue
        try:
            score = float(item[2]) if len(item) > 2 else 1.0
        except (TypeError, ValueError):
            score = 1.0
        lines.append(
            {
                "text": str(item[1]),
                "score": score,
                "x0": min(xs),
                "y0": min(ys),
                "x1": max(xs),
                "y1": max(ys),
            }
        )
    return lines


def extract_text(image_data_url: str, min_score: float = 0.0) -> str:
    """识别 PNG data URL 中的文字，按阅读顺序拼接；可过滤低置信度噪声行。"""
    lines = extract_lines(image_data_url)
    if not lines:
        return ""
    return "\n".join(
        str(item["text"])
        for item in lines
        if float(item.get("score", 1.0)) >= min_score
    )
