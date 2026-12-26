"""本地图像处理工具：由模型决定参数，实际像素编辑由 Pillow 执行。"""

import io
import json

from PIL import Image, ImageDraw, ImageFilter, UnidentifiedImageError

from .super_resolution import (
    last_super_resolution_status,
    restore_super_resolution_status,
    super_resolve_local,
)

MAX_SOURCE_PIXELS = 40_000_000
DEFAULT_SCALE = 3
MIN_SCALE = 2
MAX_SCALE = 4
MAX_WATERMARK_RATIO = 0.20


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


def _normalize_box(
    value: object,
) -> tuple[float, float, float, float] | None:
    """把模型输出的水印区域归一化为 (x0, y0, x1, y1)。"""
    if isinstance(value, dict):
        raw = [value.get("x"), value.get("y"), value.get("w"), value.get("h")]
        if any(item is None for item in raw):
            raw = [
                value.get("x0"),
                value.get("y0"),
                value.get("x1"),
                value.get("y1"),
            ]
        try:
            x, y, w, h = (float(item) for item in raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        if w > 0 and h > 0 and all(0 <= item <= 1 for item in (x, y, w, h)):
            return (x, y, x + w, y + h)
        return None
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            numbers = [float(item) for item in value]
        except (TypeError, ValueError):
            return None
        # 兼容 [x, y, w, h] 与 [x0, y0, x1, y1]
        if numbers[2] > numbers[0] and numbers[3] > numbers[1] and numbers[2] <= 1.0:
            return (numbers[0], numbers[1], numbers[2], numbers[3])
        x, y, w, h = numbers
        if w <= 0 or h <= 0:
            return None
        return (x, y, x + w, y + h)
    return None


def parse_enhance_plan(output: str) -> dict[str, object]:
    """从模型输出中解析处理计划，失败时回退到默认参数。"""
    fallback: dict[str, object] = {
        "scale": DEFAULT_SCALE,
        "sharpen": True,
        "denoise": False,
        "watermark": None,
        "description": "",
        "prompt": "",
    }
    start = output.find("{")
    end = output.rfind("}")
    if start < 0 or end <= start:
        return fallback
    try:
        data = json.loads(output[start : end + 1])
    except ValueError:
        return fallback
    if not isinstance(data, dict):
        return fallback
    try:
        scale = int(data.get("scale", DEFAULT_SCALE))
    except (TypeError, ValueError):
        scale = DEFAULT_SCALE
    scale = max(MIN_SCALE, min(MAX_SCALE, scale))
    sharpen = data.get("sharpen", True) is not False
    denoise = data.get("denoise", False) is True
    raw_watermark = data.get("watermark")
    watermark: list[tuple[float, float, float, float]] = []
    if isinstance(raw_watermark, list) and raw_watermark and not isinstance(raw_watermark[0], (int, float)):
        for item in raw_watermark:
            box = _normalize_box(item)
            if box is not None:
                watermark.append(box)
    else:
        box = _normalize_box(raw_watermark)
        if box is not None:
            watermark.append(box)
    return {
        "scale": scale,
        "sharpen": sharpen,
        "denoise": denoise,
        "watermark": watermark or None,
        "description": str(data.get("description") or "").strip(),
        "prompt": str(data.get("prompt") or "").strip(),
    }


def _pixel_boxes(
    width: int,
    height: int,
    boxes: list[tuple[float, float, float, float]],
) -> list[tuple[int, int, int, int]]:
    result: list[tuple[int, int, int, int]] = []
    for box in boxes:
        x0 = max(0, min(width - 1, int(box[0] * width)))
        y0 = max(0, min(height - 1, int(box[1] * height)))
        x1 = max(0, min(width, int(box[2] * width)))
        y1 = max(0, min(height, int(box[3] * height)))
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        if (x1 - x0) * (y1 - y0) > width * height * MAX_WATERMARK_RATIO:
            continue
        result.append((x0, y0, x1, y1))
    return result


def _stroke_mask(roi: object, cv2: object, np: object) -> object | None:
    """在疑似水印矩形内只标记文字笔画，尽量保留周围背景纹理。"""
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    background = cv2.GaussianBlur(gray, (0, 0), 5)
    diff = cv2.absdiff(gray, background)
    edge_threshold = max(12.0, float(np.percentile(diff, 88)))
    edges = (diff >= edge_threshold).astype(np.uint8) * 255
    deviation = np.abs(gray.astype(np.float32) - float(np.median(gray)))
    tone_threshold = max(18.0, float(np.percentile(deviation, 92)))
    tones = (deviation >= tone_threshold).astype(np.uint8) * 255
    strokes = cv2.bitwise_or(edges, tones)
    strokes = cv2.dilate(strokes, np.ones((3, 3), dtype=np.uint8), iterations=1)
    ratio = float(np.count_nonzero(strokes)) / strokes.size
    if ratio < 0.02 or ratio > 0.80:
        return None
    return strokes


def _inpaint_watermarks(
    target: Image.Image,
    boxes: list[tuple[float, float, float, float]],
) -> Image.Image:
    """优先用 OpenCV 只修复水印文字笔画，失败时退回相邻纹理覆盖。"""
    width, height = target.size
    pixel_boxes = _pixel_boxes(width, height, boxes)
    if not pixel_boxes:
        return target
    try:
        import cv2
        import numpy as np

        rgb = target.convert("RGB")
        arr = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)
        mask = np.zeros(arr.shape[:2], dtype=np.uint8)
        for x0, y0, x1, y1 in pixel_boxes:
            strokes = _stroke_mask(arr[y0:y1, x0:x1], cv2, np)
            if strokes is None:
                cv2.rectangle(mask, (x0, y0), (x1, y1), 255, thickness=-1)
            else:
                mask[y0:y1, x0:x1] = np.maximum(mask[y0:y1, x0:x1], strokes)
        pad = 2
        mask = cv2.dilate(
            mask,
            np.ones((pad * 2 + 1, pad * 2 + 1), dtype=np.uint8),
            iterations=1,
        )
        repaired = cv2.inpaint(arr, mask, 3, cv2.INPAINT_TELEA)
        result = Image.fromarray(cv2.cvtColor(repaired, cv2.COLOR_BGR2RGB))
        if target.mode == "RGBA":
            result.putalpha(target.getchannel("A"))
        return result
    except Exception:  # noqa: BLE001 - 无 OpenCV 时使用 Pillow 纹理覆盖兜底
        pass

    for x0, y0, x1, y1 in pixel_boxes:
        box_w, box_h = x1 - x0, y1 - y0
        region = target.crop((x0, y0, x1, y1))
        patch: Image.Image | None = None
        if y0 >= box_h:
            patch = target.crop((x0, y0 - box_h, x1, y0)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        elif height - y1 >= box_h:
            patch = target.crop((x0, y1, x1, y1 + box_h)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        elif x0 >= box_w:
            patch = target.crop((x0 - box_w, y0, x0, y1)).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        elif width - x1 >= box_w:
            patch = target.crop((x1, y0, x1 + box_w, y1)).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if patch is None:
            patch = region.filter(ImageFilter.GaussianBlur(radius=max(2, min(box_w, box_h) // 5)))
        mask = Image.new("L", (box_w, box_h), 0)
        draw = ImageDraw.Draw(mask)
        draw.rectangle((0, 0, box_w - 1, box_h - 1), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=max(1, min(box_w, box_h) // 16)))
        target.paste(patch, (x0, y0), mask)
    return target


def finalize_generated_image(
    image_bytes: bytes,
    min_width: int,
    min_height: int,
    sharpen: bool = True,
) -> tuple[bytes, int, int]:
    """把模型重绘结果统一为 PNG；仅当小于原图尺寸时放大，避免二次放大发糊。"""
    try:
        with Image.open(io.BytesIO(image_bytes)) as generated:
            generated.load()
            if generated.mode not in ("RGB", "RGBA"):
                generated = generated.convert("RGB")
            else:
                generated = generated.copy()
            if min_width > 0 and min_height > 0 and (
                generated.width < min_width or generated.height < min_height
            ):
                # 重绘模型常输出固定尺寸（如 1024），先用本地 AI 超分补足，不足再 Lanczos
                current = generated
                for _ in range(2):
                    if current.width >= min_width and current.height >= min_height:
                        break
                    buffer = io.BytesIO()
                    current.save(buffer, format="PNG")
                    upscaled = super_resolve_local(buffer.getvalue())
                    if upscaled is None or upscaled[1] <= current.width or upscaled[2] <= current.height:
                        break
                    try:
                        with Image.open(io.BytesIO(upscaled[0])) as candidate:
                            candidate.load()
                            current = candidate.convert("RGBA" if "A" in candidate.getbands() else "RGB")
                    except UnidentifiedImageError:
                        break
                generated = current
                if generated.width < min_width or generated.height < min_height:
                    factor = max(min_width / generated.width, min_height / generated.height)
                    generated = generated.resize(
                        (
                            max(min_width, int(round(generated.width * factor))),
                            max(min_height, int(round(generated.height * factor))),
                        ),
                        Image.Resampling.LANCZOS,
                    )
            if sharpen:
                generated = generated.filter(
                    ImageFilter.UnsharpMask(radius=1.0, percent=90, threshold=3)
                )
            output = io.BytesIO()
            generated.save(output, format="PNG", optimize=True)
            return output.getvalue(), generated.width, generated.height
    except UnidentifiedImageError as exc:
        raise ValueError("模型返回的图片内容无法识别") from exc


def enhance_image(
    image_bytes: bytes,
    scale: int = DEFAULT_SCALE,
    sharpen: bool = True,
    denoise: bool = False,
    watermark: tuple[float, float, float, float]
    | list[tuple[float, float, float, float]]
    | None = None,
    use_local_ai: bool = False,
    sr_model_path: str | None = None,
    sr_model_url: str | None = None,
) -> tuple[bytes, int, int]:
    """增加分辨率并输出清晰度更好的 PNG：优先本地 AI 超分，失败回退传统放大。"""
    scale = max(MIN_SCALE, min(MAX_SCALE, scale))
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            source.load()
            width, height = source.size
            if width * height > MAX_SOURCE_PIXELS:
                raise ValueError("图片尺寸过大，无法进行高清修复")
            if source.mode not in ("RGB", "RGBA"):
                source = source.convert("RGBA" if "A" in source.getbands() else "RGB")
            elif source.mode == "RGBA":
                source = source.copy()
            boxes: list[tuple[float, float, float, float]] = []
            if watermark is not None:
                if isinstance(watermark, tuple) and len(watermark) == 4 and isinstance(watermark[0], (int, float)):
                    boxes = [watermark]
                else:
                    boxes = list(watermark)
            if boxes:
                source = _inpaint_watermarks(source, boxes)
            if denoise:
                source = source.filter(ImageFilter.SMOOTH)

            target: Image.Image | None = None
            target_size = (width * scale, height * scale)
            if use_local_ai:
                cleaned = io.BytesIO()
                source.save(cleaned, format="PNG")
                sr_result = super_resolve_local(
                    cleaned.getvalue(), model_path=sr_model_path, model_url=sr_model_url
                )
                if sr_result is not None:
                    sr_bytes, sr_width, sr_height = sr_result
                    if sr_width >= width * 2 and sr_height >= height * 2:
                        first_status = last_super_resolution_status()
                        # 需要 4x 时链式再超分一次，避免 2x AI 结果被 Lanczos 硬拉到 4x
                        if scale >= 4:
                            chained = super_resolve_local(
                                sr_bytes, model_path=sr_model_path, model_url=sr_model_url
                            )
                            if chained is not None and chained[1] >= sr_width * 2 and chained[2] >= sr_height * 2:
                                sr_bytes, sr_width, sr_height = chained
                            else:
                                restore_super_resolution_status(first_status)
                        # 保持 AI 整数倍输出（2x / 4x），不把 2x 结果再插值到 3x
                        ai_scale = 4 if sr_width >= width * 3.5 and sr_height >= height * 3.5 else 2
                        ai_size = (width * ai_scale, height * ai_scale)
                        try:
                            sr_image = Image.open(io.BytesIO(sr_bytes))
                            sr_image.load()
                            if sr_image.mode not in ("RGB", "RGBA"):
                                sr_image = sr_image.convert("RGB")
                            if sr_image.size != ai_size:
                                sr_image = sr_image.resize(ai_size, Image.Resampling.LANCZOS)
                            target = sr_image
                        except UnidentifiedImageError:
                            target = None
            if target is None:
                target = source.resize(target_size, Image.Resampling.LANCZOS)
            if sharpen:
                target = target.filter(
                    ImageFilter.UnsharpMask(radius=1.1, percent=125, threshold=3)
                )
            output = io.BytesIO()
            target.save(output, format="PNG", optimize=True)
            return output.getvalue(), target.width, target.height
    except UnidentifiedImageError as exc:
        raise ValueError("图片内容无法识别，请确认是有效的图片文件") from exc
