"""RapidOCR 截图取字服务封装。"""

import base64
from functools import lru_cache

from rapidocr_onnxruntime import RapidOCR


@lru_cache(maxsize=1)
def _engine() -> RapidOCR:
    """OCR 模型较大，进程内只加载一次。"""
    return RapidOCR()


def extract_text(image_data_url: str) -> str:
    """识别 PNG data URL 中的文字，按阅读顺序拼接。"""
    encoded = image_data_url.split(",", 1)[1] if "," in image_data_url else image_data_url
    image_bytes = base64.b64decode(encoded)
    result, _ = _engine()(image_bytes)
    if not result:
        return ""
    return "\n".join(str(item[1]) for item in result)
