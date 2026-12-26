"""RapidOCR 截图取字服务封装。"""

import base64
from functools import lru_cache

from rapidocr_onnxruntime import RapidOCR


@lru_cache(maxsize=1)
def _engine() -> RapidOCR:
    """OCR 模型较大，进程内只加载一次。"""
    return RapidOCR()


def extract_lines(image_data_url: str) -> list[dict[str, object]]:
    """识别图片文字并返回每行文本、置信度与像素坐标框。"""
    encoded = image_data_url.split(",", 1)[1] if "," in image_data_url else image_data_url
    image_bytes = base64.b64decode(encoded)
    result, _ = _engine()(image_bytes)
    lines: list[dict[str, object]] = []
    for item in result or []:
        if len(item) < 2:
            continue
        box = item[0] or []
        try:
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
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


def extract_text(image_data_url: str) -> str:
    """识别 PNG data URL 中的文字，按阅读顺序拼接。"""
    lines = extract_lines(image_data_url)
    if not lines:
        return ""
    return "\n".join(str(item["text"]) for item in lines)
