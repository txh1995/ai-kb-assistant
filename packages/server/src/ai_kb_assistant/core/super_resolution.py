"""本地 AI 超分辨率：使用 ONNX Runtime 运行轻量 ESPCN 超分模型。

模型默认自动下载到 data/models，也可通过 LOCAL_SR_MODEL_PATH 指定本地模型文件；
模型不可用或推理失败时返回 None，由调用方回退到传统 Lanczos 放大。
"""

import io
import os
import time
import urllib.request
from pathlib import Path

from PIL import Image

from ..config import PROJECT_ROOT

DEFAULT_MODEL_URL = (
    "https://huggingface.co/AXERA-TECH/SuperResolution/resolve/"
    "b5f9fc9d333b3f10422f5575985bfc435eb40885/model_convert/onnx/espcn_x2_T9.onnx"
)
DEFAULT_MODEL_PATH = PROJECT_ROOT / "data" / "models" / "espcn_x2_T9.onnx"
MIN_MODEL_BYTES = 20_000
MAX_MODEL_BYTES = 50 * 1024 * 1024
MAX_SOURCE_PIXELS = 8_000_000
DOWNLOAD_COOLDOWN = 600
_download_failed_at = 0.0
_sessions: dict[str, object] = {}


def _ensure_model(model_path: str | None, model_url: str | None) -> Path | None:
    global _download_failed_at
    path = Path(model_path).expanduser() if model_path else DEFAULT_MODEL_PATH
    try:
        if path.is_file() and path.stat().st_size >= MIN_MODEL_BYTES:
            return path
    except OSError:
        pass
    url = (model_url or os.environ.get("LOCAL_SR_MODEL_URL") or DEFAULT_MODEL_URL).strip()
    if not url:
        return None
    if time.time() - _download_failed_at < DOWNLOAD_COOLDOWN:
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": "ai-kb-assistant"})
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read(MAX_MODEL_BYTES + 1)
        if len(data) < MIN_MODEL_BYTES or len(data) > MAX_MODEL_BYTES:
            raise ValueError("超分模型文件大小异常")
        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_bytes(data)
        temp_path.replace(path)
        _download_failed_at = 0.0
        return path
    except Exception:  # noqa: BLE001 - 下载失败时进入冷却并回退传统放大
        _download_failed_at = time.time()
        return None


def _load_session(path: Path) -> object | None:
    key = str(path)
    cached = _sessions.get(key)
    if cached is not None:
        return cached
    try:
        import onnxruntime as ort

        session = ort.InferenceSession(key, providers=["CPUExecutionProvider"])
        _sessions[key] = session
        return session
    except Exception:  # noqa: BLE001 - 运行环境不支持时回退
        return None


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
        tiles: list[tuple[int, int, object]] = []
        overlap = max(2, min(8, min(fixed_h, fixed_w) // 8))
        step_h = max(1, fixed_h - overlap)
        step_w = max(1, fixed_w - overlap)
        for y in range(0, height, step_h):
            for x in range(0, width, step_w):
                crop = plane[y : y + fixed_h, x : x + fixed_w]
                pad_h = fixed_h - crop.shape[0]
                pad_w = fixed_w - crop.shape[1]
                if pad_h > 0 or pad_w > 0:
                    if channels == 1:
                        padded = np.pad(crop, ((0, max(0, pad_h)), (0, max(0, pad_w))), mode="edge")
                    else:
                        padded = np.pad(
                            crop,
                            ((0, max(0, pad_h)), (0, max(0, pad_w)), (0, 0)),
                            mode="edge",
                        )
                else:
                    padded = crop
                output = run_tile(padded)
                if output is None:
                    return None
                output = output[: fixed_h * (output.shape[0] // fixed_h), : fixed_w * (output.shape[1] // fixed_w)]
                if output.shape[0] % fixed_h != 0 or output.shape[1] % fixed_w != 0:
                    return None
                tile_scale = output.shape[0] // fixed_h
                if tile_scale != output.shape[1] // fixed_w:
                    return None
                scale = tile_scale
                tiles.append((y, x, output))
        if not scale:
            return None
        if channels == 1:
            canvas = np.zeros((height * scale, width * scale), dtype=np.float32)
        else:
            canvas = np.zeros((height * scale, width * scale, channels), dtype=np.float32)
        for y, x, output in tiles:
            crop_h = min(fixed_h, height - y) * scale
            crop_w = min(fixed_w, width - x) * scale
            canvas[y * scale : y * scale + crop_h, x * scale : x * scale + crop_w] = output[
                :crop_h, :crop_w
            ]
        return canvas

    pad_h = (4 - height % 4) % 4
    pad_w = (4 - width % 4) % 4
    if channels == 1:
        padded = np.pad(plane, ((0, pad_h), (0, pad_w)), mode="edge")
    else:
        padded = np.pad(plane, ((0, pad_h), (0, pad_w), (0, 0)), mode="edge")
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
        return None
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            source.load()
            width, height = source.size
            if width < 64 or height < 64 or width * height > MAX_SOURCE_PIXELS:
                return None
            has_alpha = source.mode in ("RGBA", "LA")
            rgb = source.convert("RGB")
            alpha = source.convert("RGBA").getchannel("A") if has_alpha else None
    except Exception:  # noqa: BLE001
        return None

    model_file = _ensure_model(model_path, model_url)
    if model_file is None:
        return None
    session = _load_session(model_file)
    if session is None:
        return None
    try:
        input_meta = session.get_inputs()[0]  # type: ignore[attr-defined]
        shape = list(input_meta.shape)
    except Exception:  # noqa: BLE001
        return None
    if len(shape) != 4:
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
                return None
            out_rgb = np.clip(out_rgb, 0.0, 1.0)
            result = Image.fromarray((out_rgb * 255.0).astype("uint8"), mode="RGB")
        if alpha is not None:
            alpha = alpha.resize(result.size, Image.Resampling.BICUBIC)
            result.putalpha(alpha)
        output = io.BytesIO()
        result.save(output, format="PNG")
        return output.getvalue(), result.width, result.height
    except Exception:  # noqa: BLE001
        return None
