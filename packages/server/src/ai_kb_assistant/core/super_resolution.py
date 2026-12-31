"""本地 AI 超分辨率：使用 ONNX Runtime 运行轻量 Real-ESRGAN 超分模型。

默认模型为 Real-ESRGAN general-x4v3（SRVGGNetCompact，4 倍），也可通过
LOCAL_SR_MODEL_PATH 指定其他 ONNX 超分模型；模型不可用或推理失败时返回 None，
由调用方回退到传统 Lanczos 放大。
"""

import io
import os
import threading
import time
import urllib.request
from pathlib import Path

from PIL import Image

from ..config import PROJECT_ROOT
from .image_utils import has_transparency

_MODEL_FILE = "vlad-grig/realesr-general-x4v3-onnx/resolve/main/onnx/model.onnx"
DEFAULT_MODEL_URLS = (
    f"https://hf-mirror.com/{_MODEL_FILE}",
    f"https://huggingface.co/{_MODEL_FILE}",
)
DEFAULT_MODEL_URL = DEFAULT_MODEL_URLS[0]
DEFAULT_MODEL_PATH = PROJECT_ROOT / "data" / "models" / "realesr-general-x4v3.onnx"
MIN_MODEL_BYTES = 20_000
MAX_MODEL_BYTES = 50 * 1024 * 1024
# 动态输入模型（如 Real-ESRGAN）按块推理，避免大图一次性占用过多内存
SR_TILE_SIZE = 256
SR_TILE_PAD = 16
SR_DIRECT_MAX_SIDE = 384
def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


MAX_SOURCE_PIXELS = _env_int("LOCAL_SR_MAX_SOURCE_PIXELS", 8_500_000)
DOWNLOAD_COOLDOWN = 600
_download_failed_at = 0.0
_download_lock = threading.Lock()
_sessions: dict[str, object] = {}
_sessions_lock = threading.Lock()
_local = threading.local()


def _current_status() -> dict[str, str]:
    status = getattr(_local, "status", None)
    if not isinstance(status, dict):
        status = {"used": "false", "reason": "", "model": ""}
        _local.status = status
    return status


def last_super_resolution_status() -> dict[str, str]:
    """返回当前请求最近一次本地 AI 超分状态（线程隔离，避免并发请求串扰）。"""
    return dict(_current_status())


def reset_super_resolution_status() -> None:
    """重置状态，避免上一次修复的结果影响本次诊断。"""
    _set_status(False, "")


def restore_super_resolution_status(status: dict[str, str]) -> None:
    """恢复上一次成功的超分状态（用于链式超分第二次失败时保留诊断）。"""
    _set_status(status.get("used") == "true", status.get("reason", ""), status.get("model", ""))


def _set_status(used: bool, reason: str = "", model: str = "") -> None:
    _local.status = {"used": "true" if used else "false", "reason": reason, "model": model}


def _ensure_model(model_path: str | None, model_url: str | None) -> Path | None:
    global _download_failed_at
    path = Path(model_path).expanduser() if model_path else DEFAULT_MODEL_PATH
    try:
        if path.is_file() and path.stat().st_size >= MIN_MODEL_BYTES:
            return path
    except OSError:
        pass
    configured = (model_url or os.environ.get("LOCAL_SR_MODEL_URL") or "").strip()
    urls = (configured,) if configured else DEFAULT_MODEL_URLS
    if not urls:
        return None
    # 并发首次请求时串行下载，避免多个线程同时写同一个临时文件
    with _download_lock:
        try:
            if path.is_file() and path.stat().st_size >= MIN_MODEL_BYTES:
                return path
        except OSError:
            pass
        if time.time() - _download_failed_at < DOWNLOAD_COOLDOWN:
            return None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            last_error: Exception | None = None
            for url in urls:
                try:
                    request = urllib.request.Request(url, headers={"User-Agent": "ai-kb-assistant"})
                    with urllib.request.urlopen(request, timeout=30) as response:
                        data = response.read(MAX_MODEL_BYTES + 1)
                    if len(data) < MIN_MODEL_BYTES or len(data) > MAX_MODEL_BYTES:
                        raise ValueError("超分模型文件大小异常")
                    temp_path = path.with_suffix(f".{threading.get_ident()}.tmp")
                    temp_path.write_bytes(data)
                    temp_path.replace(path)
                    _download_failed_at = 0.0
                    return path
                except Exception as exc:  # noqa: BLE001 - 依次尝试下一个镜像地址
                    last_error = exc
            raise last_error or RuntimeError("超分模型下载失败")
        except Exception:  # noqa: BLE001 - 下载失败时进入冷却并回退传统放大
            _download_failed_at = time.time()
            return None


def _load_session(path: Path) -> object | None:
    key = str(path)
    with _sessions_lock:
        cached = _sessions.get(key)
        if cached is not None:
            return cached
    try:
        import onnxruntime as ort

        session = ort.InferenceSession(key, providers=["CPUExecutionProvider"])
    except Exception:  # noqa: BLE001 - 运行环境不支持时回退
        return None
    with _sessions_lock:
        existing = _sessions.get(key)
        if existing is not None:
            return existing
        _sessions[key] = session
    return session


def _normalize_output(output: object, channels: int, nhwc: bool) -> object | None:
    """把模型输出统一成 (H, W, C)（C=1 时为 (H, W)）的 float32 数组。"""
    import numpy as np

    arr = np.asarray(output, dtype=np.float32)
    if arr.ndim == 4:
        arr = arr[0]
    if channels == 1:
        if arr.ndim == 3:
            if arr.shape[-1] == 1:
                arr = arr[..., 0]
            elif arr.shape[0] == 1:
                arr = arr[0]
            else:
                return None
        if arr.ndim != 2:
            return None
        return arr
    if arr.ndim != 3:
        return None
    if nhwc:
        if arr.shape[-1] != channels and arr.shape[0] == channels:
            arr = np.transpose(arr, (1, 2, 0))
    else:
        if arr.shape[0] == channels:
            arr = np.transpose(arr, (1, 2, 0))
    if arr.shape[-1] != channels:
        return None
    return arr


def _infer_plane(
    session: object,
    input_meta: object,
    plane: object,
    channels: int,
    nhwc: bool,
    fixed_h: int | None,
    fixed_w: int | None,
) -> object | None:
    """对 (H, W, C) 或 (H, W) 的 0..1 浮点图像做推理，返回统一布局的输出。"""
    import numpy as np

    def run_tile(tile: object) -> object | None:
        if channels == 1:
            data = tile[:, :, None] if nhwc else tile[None, :, :]
            data = data[None, ...] if channels == 1 else data
        else:
            data = tile if nhwc else np.transpose(tile, (2, 0, 1))
            data = data[None, ...]
        try:
            feeds = {getattr(input_meta, "name"): np.ascontiguousarray(data, dtype=np.float32)}
            outputs = session.run(None, feeds)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return None
        if not outputs:
            return None
        return _normalize_output(outputs[0], channels, nhwc)

    height, width = plane.shape[:2]
    if fixed_h and fixed_w:
        scale: int | None = None
        canvas: object | None = None
        weights: object | None = None
        overlap = max(8, min(64, min(fixed_h, fixed_w) // 16))
        step_h = max(1, fixed_h - overlap)
        step_w = max(1, fixed_w - overlap)
        # 重叠区按羽化权重融合，避免固定尺寸模型分块推理产生接缝
        for y in range(0, height, step_h):
            for x in range(0, width, step_w):
                crop = plane[y : y + fixed_h, x : x + fixed_w]
                pad_h = fixed_h - crop.shape[0]
                pad_w = fixed_w - crop.shape[1]
                if pad_h > 0 or pad_w > 0:
                    pad_mode = "reflect" if crop.shape[0] > 1 and crop.shape[1] > 1 else "edge"
                    pad_spec = ((0, max(0, pad_h)), (0, max(0, pad_w)))
                    if channels != 1:
                        pad_spec = (*pad_spec, (0, 0))
                    try:
                        padded = np.pad(crop, pad_spec, mode=pad_mode)
                    except ValueError:
                        padded = np.pad(crop, pad_spec, mode="edge")
                else:
                    padded = crop
                output = run_tile(padded)
                if output is None:
                    return None
                output = output[
                    : fixed_h * (output.shape[0] // fixed_h),
                    : fixed_w * (output.shape[1] // fixed_w),
                ]
                if output.shape[0] % fixed_h != 0 or output.shape[1] % fixed_w != 0:
                    return None
                tile_scale = output.shape[0] // fixed_h
                if tile_scale != output.shape[1] // fixed_w:
                    return None
                if scale is None:
                    scale = tile_scale
                    if channels == 1:
                        canvas = np.zeros((height * scale, width * scale), dtype=np.float32)
                    else:
                        canvas = np.zeros(
                            (height * scale, width * scale, channels), dtype=np.float32
                        )
                    weights = np.zeros((height * scale, width * scale), dtype=np.float32)
                elif tile_scale != scale:
                    return None
                crop_h = min(fixed_h, height - y) * scale
                crop_w = min(fixed_w, width - x) * scale
                weight = np.ones((crop_h, crop_w), dtype=np.float32)
                ov_h = min(overlap // 2, crop_h // 2, (height - y) * scale - crop_h // 2)
                ov_w = min(overlap // 2, crop_w // 2, (width - x) * scale - crop_w // 2)
                if y > 0 and ov_h > 0:
                    weight[:ov_h] *= np.linspace(0.0, 1.0, ov_h, dtype=np.float32)[:, None]
                if y + fixed_h < height and ov_h > 0:
                    weight[-ov_h:] *= np.linspace(1.0, 0.0, ov_h, dtype=np.float32)[:, None]
                if x > 0 and ov_w > 0:
                    weight[:, :ov_w] *= np.linspace(0.0, 1.0, ov_w, dtype=np.float32)[None, :]
                if x + fixed_w < width and ov_w > 0:
                    weight[:, -ov_w:] *= np.linspace(1.0, 0.0, ov_w, dtype=np.float32)[None, :]
                weight = np.maximum(weight, 1e-3)
                region = canvas[
                    y * scale : y * scale + crop_h, x * scale : x * scale + crop_w
                ]
                weight_region = weights[
                    y * scale : y * scale + crop_h, x * scale : x * scale + crop_w
                ]
                tile = output[:crop_h, :crop_w]
                if channels == 1:
                    region += tile * weight
                else:
                    region += tile * weight[:, :, None]
                weight_region += weight
        if canvas is None or weights is None or scale is None:
            return None
        if channels == 1:
            return canvas / np.maximum(weights, 1e-3)
        return canvas / np.maximum(weights[:, :, None], 1e-3)

    if height > SR_DIRECT_MAX_SIDE or width > SR_DIRECT_MAX_SIDE:
        scale: int | None = None
        canvas: object | None = None
        for y in range(0, height, SR_TILE_SIZE):
            for x in range(0, width, SR_TILE_SIZE):
                y0, x0 = max(0, y - SR_TILE_PAD), max(0, x - SR_TILE_PAD)
                y1, x1 = min(height, y + SR_TILE_SIZE + SR_TILE_PAD), min(
                    width, x + SR_TILE_SIZE + SR_TILE_PAD
                )
                crop = plane[y0:y1, x0:x1]
                crop_h, crop_w = crop.shape[:2]
                pad_h = (4 - crop_h % 4) % 4
                pad_w = (4 - crop_w % 4) % 4
                pad_mode = "reflect" if crop_h > 1 and crop_w > 1 else "edge"
                if channels == 1:
                    padded = np.pad(crop, ((0, pad_h), (0, pad_w)), mode=pad_mode)
                else:
                    padded = np.pad(
                        crop, ((0, pad_h), (0, pad_w), (0, 0)), mode=pad_mode
                    )
                output = run_tile(padded)
                if output is None:
                    return None
                padded_h, padded_w = padded.shape[:2]
                out_h, out_w = output.shape[:2]
                if out_h % padded_h != 0 or out_w % padded_w != 0:
                    return None
                tile_scale = out_h // padded_h
                if tile_scale <= 0 or tile_scale != out_w // padded_w:
                    return None
                if scale is None:
                    scale = tile_scale
                    if channels == 1:
                        canvas = np.zeros((height * scale, width * scale), dtype=np.float32)
                    else:
                        canvas = np.zeros(
                            (height * scale, width * scale, channels), dtype=np.float32
                        )
                elif tile_scale != scale:
                    return None
                # 去掉分块重叠与右侧/底部补边，只写回当前块负责的区域
                region = output[
                    (y - y0) * scale : (y - y0 + min(SR_TILE_SIZE, height - y)) * scale,
                    (x - x0) * scale : (x - x0 + min(SR_TILE_SIZE, width - x)) * scale,
                ]
                out_y0, out_x0 = y * scale, x * scale
                out_y1, out_x1 = out_y0 + region.shape[0], out_x0 + region.shape[1]
                if channels == 1:
                    canvas[out_y0:out_y1, out_x0:out_x1] = region
                else:
                    canvas[out_y0:out_y1, out_x0:out_x1, :] = region
        return canvas

    pad_h = (4 - height % 4) % 4
    pad_w = (4 - width % 4) % 4
    if channels == 1:
        padded = np.pad(plane, ((0, pad_h), (0, pad_w)), mode="reflect")
    else:
        padded = np.pad(plane, ((0, pad_h), (0, pad_w), (0, 0)), mode="reflect")
    output = run_tile(padded)
    if output is None:
        return None
    out_h, out_w = output.shape[:2]
    padded_h, padded_w = padded.shape[:2]
    if out_h % padded_h != 0 or out_w % padded_w != 0:
        return None
    scale_h, scale_w = out_h // padded_h, out_w // padded_w
    if scale_h <= 0 or scale_h != scale_w:
        return None
    return output[: height * scale_h, : width * scale_w]


def super_resolve_local(
    image_bytes: bytes,
    model_path: str | None = None,
    model_url: str | None = None,
) -> tuple[bytes, int, int] | None:
    """本地 ONNX AI 超分；成功返回 (PNG 字节, 宽, 高)，失败返回 None。"""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        _set_status(False, "本地缺少 numpy/onnx 运行环境")
        return None
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            source.load()
            width, height = source.size
            if width < 64 or height < 64:
                _set_status(False, "图片尺寸过小（小于 64×64），无法进行本地 AI 超分")
                return None
            if width * height > MAX_SOURCE_PIXELS:
                _set_status(
                    False,
                    f"图片尺寸超出本地 AI 超分支持范围（上限约 {MAX_SOURCE_PIXELS // 10000} 万像素）",
                )
                return None
            has_alpha = has_transparency(source)
            rgb = source.convert("RGB")
            alpha = source.convert("RGBA").getchannel("A") if has_alpha else None
    except Exception:  # noqa: BLE001
        _set_status(False, "图片内容无法识别，无法进行本地 AI 超分")
        return None

    model_file = _ensure_model(model_path, model_url)
    if model_file is None:
        _set_status(False, "本地超分模型未就绪，请检查网络或配置 LOCAL_SR_MODEL_PATH")
        return None
    session = _load_session(model_file)
    if session is None:
        _set_status(False, "本地超分模型加载失败，请检查模型文件或 onnxruntime 安装", str(model_file))
        return None
    try:
        input_meta = session.get_inputs()[0]  # type: ignore[attr-defined]
        shape = list(input_meta.shape)
    except Exception:  # noqa: BLE001
        _set_status(False, "本地超分模型输入格式不兼容", str(model_file))
        return None
    if len(shape) != 4:
        _set_status(False, "本地超分模型输入维度不兼容", str(model_file))
        return None
    if isinstance(shape[1], int) and shape[1] in (1, 3):
        nhwc = False
        channels = shape[1]
        fixed_h_raw, fixed_w_raw = shape[2], shape[3]
    elif isinstance(shape[3], int) and shape[3] in (1, 3):
        nhwc = True
        channels = shape[3]
        fixed_h_raw, fixed_w_raw = shape[1], shape[2]
    else:
        _set_status(False, "本地超分模型通道格式不兼容", str(model_file))
        return None
    fixed_h = fixed_h_raw if isinstance(fixed_h_raw, int) and fixed_h_raw > 0 else None
    fixed_w = fixed_w_raw if isinstance(fixed_w_raw, int) and fixed_w_raw > 0 else None

    try:
        if channels == 1:
            ycbcr = rgb.convert("YCbCr")
            y, cb, cr = ycbcr.split()
            y_arr = np.asarray(y, dtype=np.float32) / 255.0
            out_y = _infer_plane(session, input_meta, y_arr, 1, nhwc, fixed_h, fixed_w)
            if out_y is None:
                _set_status(False, "本地超分模型推理失败", str(model_file))
                return None
            out_y = np.clip(out_y, 0.0, 1.0)
            oy, ox = out_y.shape[:2]
            cb = cb.resize((ox, oy), Image.Resampling.BICUBIC)
            cr = cr.resize((ox, oy), Image.Resampling.BICUBIC)
            y_img = Image.fromarray((out_y * 255.0).astype("uint8"), mode="L")
            result = Image.merge("YCbCr", (y_img, cb, cr)).convert("RGB")
        else:
            rgb_arr = np.asarray(rgb, dtype=np.float32) / 255.0
            out_rgb = _infer_plane(session, input_meta, rgb_arr, 3, nhwc, fixed_h, fixed_w)
            if out_rgb is None:
                _set_status(False, "本地超分模型推理失败", str(model_file))
                return None
            out_rgb = np.clip(out_rgb, 0.0, 1.0)
            result = Image.fromarray((out_rgb * 255.0).astype("uint8"), mode="RGB")
        if alpha is not None:
            alpha = alpha.resize(result.size, Image.Resampling.BICUBIC)
            result.putalpha(alpha)
        output = io.BytesIO()
        result.save(output, format="PNG")
        _set_status(True, "", str(model_file))
        return output.getvalue(), result.width, result.height
    except Exception:  # noqa: BLE001
        _set_status(False, "本地超分模型推理时出错", str(model_file))
        return None
