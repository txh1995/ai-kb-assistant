"""本地图像处理工具：由模型决定参数，实际像素编辑由 Pillow 执行。"""

import io
import json
import math
import os

from PIL import Image, ImageDraw, ImageFilter, UnidentifiedImageError

from .image_utils import has_transparency
from .super_resolution import (
    last_super_resolution_status,
    restore_super_resolution_status,
    super_resolve_local,
)


def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


MAX_IMAGE_PIXELS = _env_int("IMAGE_MAX_OUTPUT_PIXELS", 24_000_000)
# 本地 AI 超分（4 倍模型）在 CPU 上耗时随像素增长明显，超过该值改用 Lanczos
AI_SR_MAX_INPUT_PIXELS = _env_int("IMAGE_AI_SR_MAX_INPUT_PIXELS", 1_500_000)
MAX_SOURCE_PIXELS = MAX_IMAGE_PIXELS
DEFAULT_SCALE = 3
MIN_SCALE = 2
MAX_SCALE = 4
MAX_WATERMARK_RATIO = 0.20
MAX_TOTAL_WATERMARK_RATIO = 0.25


def effective_scale(width: int, height: int, scale: int) -> float:
    """按输出像素上限收窄放大倍率，避免大图高倍放大导致内存/超时失控。"""
    pixels = max(1, width * height)
    if pixels > MAX_IMAGE_PIXELS:
        raise ValueError(
            f"图片尺寸过大（超过 {MAX_IMAGE_PIXELS // 10000} 万像素），无法进行高清修复"
        )
    limit = math.sqrt(MAX_IMAGE_PIXELS / pixels)
    return max(0.1, min(float(scale), limit))


def inspect_image(image_bytes: bytes) -> dict[str, object]:
    """读取并校验图片基础信息；无法识别或不支持的格式统一转成中文 ValueError。"""
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            # 完整解码以识别截断/损坏文件，避免后续环节才抛 500
            image.load()
            width, height = image.size
            if width <= 0 or height <= 0:
                raise ValueError("图片尺寸异常，无法进行高清修复")
            return {
                "width": width,
                "height": height,
                "format": image.format or "unknown",
                "mode": image.mode,
                "megapixels": round(width * height / 1_000_000, 2),
            }
    except UnidentifiedImageError as exc:
        raise ValueError(
            "图片内容无法识别，仅支持 PNG/JPG/WebP/BMP 等位图（不支持 SVG 矢量图）"
        ) from exc
    except Image.DecompressionBombError as exc:
        raise ValueError("图片尺寸过大，无法进行高清修复") from exc
    except OSError as exc:
        raise ValueError("图片数据不完整或已损坏，无法读取") from exc


def _normalize_box(
    value: object,
) -> tuple[float, float, float, float] | None:
    """把模型输出的水印区域归一化为 (x0, y0, x1, y1)。"""
    if isinstance(value, dict):
        if all(value.get(key) is not None for key in ("x0", "y0", "x1", "y1")):
            try:
                x0, y0, x1, y1 = (
                    float(value[key]) for key in ("x0", "y0", "x1", "y1")  # type: ignore[arg-type]
                )
            except (TypeError, ValueError):
                return None
            if x1 > x0 and y1 > y0 and all(0 <= item <= 1 for item in (x0, y0, x1, y1)):
                return (x0, y0, x1, y1)
            return None
        try:
            x, y, w, h = (float(value.get(key)) for key in ("x", "y", "w", "h"))  # type: ignore[arg-type]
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
        x0, y0, third, fourth = numbers
        # 与接口约定一致，优先按 [x, y, w, h] 解析；超出边界再兼容 [x0, y0, x1, y1]
        if third > 0 and fourth > 0 and x0 + third <= 1.05 and y0 + fourth <= 1.05:
            return (x0, y0, min(1.0, x0 + third), min(1.0, y0 + fourth))
        if third > x0 and fourth > y0:
            return (x0, y0, min(1.0, third), min(1.0, fourth))
        return None
    return None


def _as_bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
    return default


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
    sharpen = _as_bool(data.get("sharpen", True), True)
    denoise = _as_bool(data.get("denoise", False), False)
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
    image_area = width * height
    # 视觉模型给出的水印框通常偏紧，这里外扩少量像素，覆盖水印笔画边缘与光晕
    margin = max(2, min(12, int(round(min(width, height) * 0.01))))
    candidates: list[tuple[int, int, int, int]] = []
    for box in boxes:
        raw_x0 = max(0, min(width, int(box[0] * width)))
        raw_y0 = max(0, min(height, int(box[1] * height)))
        raw_x1 = max(0, min(width, int(box[2] * width)))
        raw_y1 = max(0, min(height, int(box[3] * height)))
        if raw_x1 - raw_x0 < 3 or raw_y1 - raw_y0 < 3:
            continue
        # 面积上限按模型原始框判断，避免外扩留边把合法的角标区域挤出上限
        if (raw_x1 - raw_x0) * (raw_y1 - raw_y0) > image_area * MAX_WATERMARK_RATIO:
            continue
        x0 = max(0, raw_x0 - margin)
        y0 = max(0, raw_y0 - margin)
        x1 = min(width, raw_x1 + margin)
        y1 = min(height, raw_y1 + margin)
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        candidates.append((x0, y0, x1, y1))
    # 小框优先（更可能是角标/签名水印），并限制总覆盖面积，避免多框叠加擦掉大片画面
    candidates.sort(key=lambda item: (item[2] - item[0]) * (item[3] - item[1]))
    result: list[tuple[int, int, int, int]] = []
    total = 0
    budget = image_area * MAX_TOTAL_WATERMARK_RATIO
    for x0, y0, x1, y1 in candidates:
        area = (x1 - x0) * (y1 - y0)
        if total + area > budget:
            continue
        result.append((x0, y0, x1, y1))
        total += area
    return result


def _adaptive_sharpen(
    image: Image.Image, source_width: int, source_height: int
) -> Image.Image:
    """低分辨率原图放大后需要更强的局部对比与锐化，高分辨率则保持克制避免噪点。"""
    low_res = min(source_width or 0, source_height or 0) < 600
    strength = 180 if low_res else 110
    sharpened = image.filter(
        ImageFilter.UnsharpMask(radius=1.2 if low_res else 1.0, percent=strength, threshold=2)
    )
    if not low_res:
        return sharpened
    try:
        import cv2
        import numpy as np

        rgb = np.array(sharpened.convert("RGB"))
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
        luma, a, b = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=1.2, tileGridSize=(8, 8))
        enhanced = cv2.cvtColor(cv2.merge((clahe.apply(luma), a, b)), cv2.COLOR_LAB2RGB)
        result = Image.fromarray(enhanced)
        if sharpened.mode == "RGBA":
            result.putalpha(sharpened.getchannel("A"))
        return result
    except Exception:  # noqa: BLE001 - 无 OpenCV 时仅保留 UnsharpMask
        return sharpened


def _stroke_mask(roi: object, cv2: object, np: object) -> object:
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
    if ratio > 0.85:
        # 纹理过密无法可靠区分笔画时使用整框，后续仍受总覆盖面积上限约束
        return np.full_like(strokes, 255)
    # 稀疏笔画只修检测到的部分，不再退回整块矩形把小水印周围背景糊掉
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
        box_area_limit = width * height * 0.06
        for x0, y0, x1, y1 in pixel_boxes:
            box_area = (x1 - x0) * (y1 - y0)
            if box_area <= box_area_limit:
                # 小水印直接整框修复，彻底去除半透明/描边残留，避免只擦笔画留下印子
                mask[y0:y1, x0:x1] = 255
            else:
                strokes = _stroke_mask(arr[y0:y1, x0:x1], cv2, np)
                mask[y0:y1, x0:x1] = np.maximum(mask[y0:y1, x0:x1], strokes)
        pad = 3
        mask = cv2.dilate(
            mask,
            np.ones((pad * 2 + 1, pad * 2 + 1), dtype=np.uint8),
            iterations=1,
        )
        if float(np.count_nonzero(mask)) / mask.size > MAX_TOTAL_WATERMARK_RATIO:
            return target
        repaired = cv2.inpaint(arr, mask, 5, cv2.INPAINT_TELEA)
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
    sr_model_path: str | None = None,
    sr_model_url: str | None = None,
) -> tuple[bytes, int, int]:
    """把模型重绘结果统一为 PNG；不足原图尺寸时使用同一份超分配置补足。"""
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
                    upscaled = super_resolve_local(
                        buffer.getvalue(),
                        model_path=sr_model_path,
                        model_url=sr_model_url,
                    )
                    if (
                        upscaled is None
                        or upscaled[1] <= current.width
                        or upscaled[2] <= current.height
                        or upscaled[1] * upscaled[2] > MAX_IMAGE_PIXELS
                    ):
                        break
                    try:
                        with Image.open(io.BytesIO(upscaled[0])) as candidate:
                            candidate.load()
                            current = candidate.convert(
                                "RGBA" if has_transparency(candidate) else "RGB"
                            )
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
                generated = _adaptive_sharpen(generated, min_width, min_height)
            output = io.BytesIO()
            generated.save(output, format="PNG", optimize=True)
            return output.getvalue(), generated.width, generated.height
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("模型返回的图片内容无法识别或已损坏") from exc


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
    report: dict[str, object] | None = None,
) -> tuple[bytes, int, int]:
    """增加分辨率并输出清晰度更好的 PNG：优先本地 AI 超分，失败回退传统放大。"""
    scale = max(MIN_SCALE, min(MAX_SCALE, scale))
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            source.load()
            width, height = source.size
            limited_scale = effective_scale(width, height, scale)
            if report is not None:
                report["effective_scale"] = limited_scale
                report["clamped"] = limited_scale < float(scale) - 1e-6
            if source.mode not in ("RGB", "RGBA"):
                source = source.convert("RGBA" if has_transparency(source) else "RGB")
            elif source.mode == "RGBA":
                source = source.copy()
            boxes: list[tuple[float, float, float, float]] = []
            if watermark is not None:
                if isinstance(watermark, tuple) and len(watermark) == 4 and isinstance(watermark[0], (int, float)):
                    boxes = [watermark]
                else:
                    boxes = list(watermark)
            if denoise:
                source = source.filter(ImageFilter.SMOOTH)

            target: Image.Image | None = None
            target_size = (
                max(1, int(round(width * limited_scale))),
                max(1, int(round(height * limited_scale))),
            )
            if use_local_ai and width * height > AI_SR_MAX_INPUT_PIXELS:
                if report is not None:
                    report["ai_sr_skipped"] = (
                        f"图片像素较多（超过 {AI_SR_MAX_INPUT_PIXELS // 10000} 万像素），"
                        "为控制本地推理耗时已跳过 AI 超分"
                    )
            elif use_local_ai:
                cleaned = io.BytesIO()
                source.save(cleaned, format="PNG")
                sr_result = super_resolve_local(
                    cleaned.getvalue(), model_path=sr_model_path, model_url=sr_model_url
                )
                if sr_result is not None:
                    sr_bytes, sr_width, sr_height = sr_result
                    if sr_width >= width * 2 and sr_height >= height * 2:
                        first_status = last_super_resolution_status()
                        # 3x/4x 时若模型只给到 2x 结果则链式再超分一次到 4x，再缩至目标倍率；
                        # 4x 模型单次已达标时不再重复链式放大
                        if (
                            limited_scale >= 2.9
                            and sr_width < width * 3.5
                            and sr_height < height * 3.5
                            and sr_width * sr_height * 4 <= MAX_IMAGE_PIXELS
                        ):
                            chained = super_resolve_local(
                                sr_bytes, model_path=sr_model_path, model_url=sr_model_url
                            )
                            if chained is not None and chained[1] >= sr_width * 2 and chained[2] >= sr_height * 2:
                                sr_bytes, sr_width, sr_height = chained
                            else:
                                restore_super_resolution_status(first_status)
                        try:
                            sr_image = Image.open(io.BytesIO(sr_bytes))
                            sr_image.load()
                            if sr_image.mode not in ("RGB", "RGBA"):
                                sr_image = sr_image.convert("RGB")
                            if sr_image.size != target_size:
                                sr_image = sr_image.resize(target_size, Image.Resampling.LANCZOS)
                            target = sr_image
                        except UnidentifiedImageError:
                            target = None
            if target is None:
                target = source.resize(target_size, Image.Resampling.LANCZOS)
            if sharpen:
                target = _adaptive_sharpen(target, width, height)
            if boxes:
                # 在最终分辨率上擦除，避免放大后残留或超分重建水印纹理
                target = _inpaint_watermarks(target, boxes)
            output = io.BytesIO()
            target.save(output, format="PNG", optimize=True)
            return output.getvalue(), target.width, target.height
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("图片内容无法识别或已损坏，请确认是有效的位图文件") from exc
