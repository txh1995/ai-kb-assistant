"""图片处理共享工具：透明通道判定等跨模块复用逻辑。"""

from PIL import Image


def has_transparency(image: Image.Image) -> bool:
    """判断图片是否包含透明信息，覆盖 RGBA/LA/PA 以及带 transparency 的 P/RGB 图。"""
    if image.mode in ("RGBA", "LA", "PA", "RGBa", "La"):
        return True
    return image.mode in ("P", "RGB", "L") and "transparency" in image.info
