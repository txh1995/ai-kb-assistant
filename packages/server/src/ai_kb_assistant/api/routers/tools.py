"""工具路由：截图取字、翻译、文件上传与联网搜索。"""

import base64
import json
import mimetypes
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlmodel import Session as DBSession

from ...config import Settings as AppSettings
from ...config import get_settings
from ...core.image_tools import (
    DEFAULT_SCALE,
    MAX_IMAGE_PIXELS,
    enhance_image,
    finalize_generated_image,
    inspect_image,
    parse_enhance_plan,
)
from ...core.llm import chat_endpoint, resolve_official_provider
from ...core.ocr import extract_lines, extract_text
from ...core.settings import load_settings
from ...core.super_resolution import (
    last_super_resolution_status,
    reset_super_resolution_status,
)
from ...db.session import get_session
from ...schemas import (
    ImageEnhanceRequest,
    ProviderRead,
    ImageEnhanceResponse,
    OcrRequest,
    OcrResponse,
    PromptRequest,
    PromptResponse,
    TranslateBlocksRequest,
    TranslateBlocksResponse,
    TranslateRequest,
    TranslateResponse,
)
from ..deps import verify_api_token
from ..errors import api_error

router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(verify_api_token)])
# 下载端点由随机一次性 key 保护，供扩展 downloads API 直接按 URL 下载（无需自定义请求头）
file_router = APIRouter(prefix="/tools", tags=["tools"])

_ENHANCE_FILE_TTL = 120
_MAX_ENHANCE_FILES = 8
_enhance_temp_dir = Path(tempfile.gettempdir()) / f"ai-kb-enhance-{os.getpid()}"
_enhance_files: dict[str, tuple[float, str, Path]] = {}
_enhance_files_lock = threading.Lock()
_enhance_cleanup_started = False


def _remove_enhance_file_locked(key: str) -> None:
    item = _enhance_files.pop(key, None)
    if item is None:
        return
    try:
        item[2].unlink(missing_ok=True)
    except OSError:
        pass


def _prune_enhance_files_locked(now: float | None = None) -> None:
    current = now or time.time()
    expired = [
        item_key
        for item_key, (created_at, _, _) in _enhance_files.items()
        if current - created_at > _ENHANCE_FILE_TTL
    ]
    for item_key in expired:
        _remove_enhance_file_locked(item_key)


def _enhance_cleanup_loop() -> None:
    while True:
        time.sleep(30)
        with _enhance_files_lock:
            _prune_enhance_files_locked()


def _ensure_enhance_cleanup() -> None:
    global _enhance_cleanup_started
    if _enhance_cleanup_started:
        return
    _enhance_cleanup_started = True
    threading.Thread(
        target=_enhance_cleanup_loop, name="enhance-file-cleanup", daemon=True
    ).start()


def _store_enhance_file(data: bytes, filename: str) -> str | None:
    key = uuid.uuid4().hex
    now = time.time()
    _ensure_enhance_cleanup()
    try:
        _enhance_temp_dir.mkdir(parents=True, exist_ok=True)
        path = _enhance_temp_dir / f"{key}.png"
        path.write_bytes(data)
    except OSError:
        return None
    with _enhance_files_lock:
        _prune_enhance_files_locked(now)
        while len(_enhance_files) >= _MAX_ENHANCE_FILES:
            oldest = min(_enhance_files, key=lambda item_key: _enhance_files[item_key][0])
            _remove_enhance_file_locked(oldest)
        _enhance_files[key] = (now, filename, path)
    return f"/tools/image-enhance/file/{key}"


def _get_enhance_file(key: str) -> tuple[str, bytes] | None:
    now = time.time()
    with _enhance_files_lock:
        _prune_enhance_files_locked(now)
        item = _enhance_files.get(key)
        if item is None:
            return None
        created_at, filename, path = item
        if now - created_at > _ENHANCE_FILE_TTL:
            _remove_enhance_file_locked(key)
            return None
        try:
            data = path.read_bytes()
        except OSError:
            _remove_enhance_file_locked(key)
            return None
    return filename, data


@file_router.get("/image-enhance/file/{key}")
def download_enhanced_image(key: str) -> Response:
    item = _get_enhance_file(key)
    if item is None:
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "ENHANCE_FILE_EXPIRED",
            "修复结果已过期或不存在，请重新处理图片",
        )
    filename, data = item
    encoded = urllib.parse.quote(filename)
    return Response(
        content=data,
        media_type="image/png",
        headers={
            "Content-Disposition": f"attachment; filename=\"enhanced.png\"; filename*=UTF-8''{encoded}"
        },
    )


OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_MODEL = "qwen3:8b"
TRANSLATE_TIMEOUT = 20
VISION_TIMEOUT = 90


def _brief_http_error(raw: str) -> str:
    """从厂商错误响应体中提取简短中文可读原因。"""
    try:
        body = json.loads(raw)
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"][:160]
        if isinstance(body, dict) and isinstance(body.get("message"), str):
            return body["message"][:160]
    except ValueError:
        pass
    return (raw or "").strip()[:120] or "未知上游错误"


def _describe_upstream_error(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        raw = exc.read().decode("utf-8", errors="replace")
        return f"HTTP {exc.code}：{_brief_http_error(raw)}"
    if isinstance(exc, TimeoutError):
        return "请求超时"
    if isinstance(exc, (urllib.error.URLError, OSError)):
        return "无法连接模型服务"
    return str(exc)[:140]


def _local_ollama_model(providers: Sequence[ProviderRead] | None) -> str:
    for provider in providers or []:
        if provider.type == "local" and provider.model:
            return provider.model
    return DEFAULT_MODEL


def _chat_completion_with_retry(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout: int = TRANSLATE_TIMEOUT,
) -> str:
    """JSON 模式被厂商拒绝时自动去掉 response_format 重试一次。"""
    kwargs = {} if timeout == TRANSLATE_TIMEOUT else {"timeout": timeout}
    try:
        return _chat_completion(url, payload, headers, **kwargs)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 422) and "response_format" in payload:
            fallback = {key: value for key, value in payload.items() if key != "response_format"}
            return _chat_completion(url, fallback, headers, **kwargs)
        raise


def _chat_completion(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout: int = TRANSLATE_TIMEOUT,
) -> str:
    """调用 OpenAI 兼容的 chat 接口，返回纯文本内容。"""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))

    blocks = body.get("content")
    if isinstance(blocks, list):
        return "".join(
            str(block.get("text", ""))
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        ).strip()
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message", {})
        return str(message.get("content", "")).strip()
    message = body.get("message", {})
    return str(message.get("content", "")).strip()


TRANSLATE_SYSTEM = (
    "你是专业翻译助手。请把用户提供的文本准确、通顺地翻译成{target_lang}，"
    "只输出译文，不要添加解释、注释或原文。"
)
TRANSLATE_BLOCKS_SYSTEM = (
    "你是专业翻译助手。用户会提供一组按行编号的原文，格式为「序号|原文」。"
    "请把每一条准确、通顺地翻译成{target_lang}，并严格按相同序号逐行输出「序号|译文」。"
    "输出行数与序号必须与输入完全一致，不要添加解释、注释或多余空行。"
)
PROMPT_SYSTEM = (
    "你是专业的 AI 提示词工程师。请根据图片内容识别结果，提炼核心需求，"
    "生成一段清晰、具体、可直接使用的中文提示词。只输出提示词正文，不要解释、不要加标题。"
)
VISION_RECOGNIZE_SYSTEM = (
    "你是图像识别助手。请先客观、详细地识别图片内容，包括主体、场景、人物/物体、文字、"
    "画面风格、色彩与构图，用中文分点输出识别结果。只输出识别内容，不要生成提示词。"
)


def _supports_json_mode(base_url: str) -> bool:
    lowered = base_url.lower()
    return any(
        host in lowered
        for host in (
            "api.openai.com",
            "api.deepseek.com",
            "dashscope.aliyuncs.com",
            "api.moonshot.cn",
            "open.bigmodel.cn",
            "ark.cn-beijing.volces.com",
            "api.x.ai",
            "api.mistral.ai",
            "openrouter.ai",
            "api.minimax.cn",
            "api.minimax.io",
            "api.hunyuan.cloud.tencent.com",
        )
    )


def _chat_with_fallback(
    system_prompt: str,
    text: str,
    label: str,
    providers: Sequence[ProviderRead] | None = None,
    config: AppSettings | None = None,
    json_mode: bool = False,
    prefer_model: str = "",
) -> str:
    """优先使用当前选中的模型；否则先本地 Ollama，再退回官方厂商或环境变量兜底。"""
    cfg = config if isinstance(config, AppSettings) else get_settings()
    selected = next(
        (
            item
            for item in providers or []
            if item.type == "official"
            and item.baseUrl
            and prefer_model
            and item.model == prefer_model
            and (item.apiKey or cfg.official_api_key)
        ),
        None,
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": text},
    ]
    if selected is None:
        ollama_payload: dict[str, Any] = {
            "model": _local_ollama_model(providers),
            "stream": False,
            "messages": messages,
        }
        if json_mode:
            ollama_payload["format"] = "json"
        try:
            result = _chat_completion(OLLAMA_CHAT_URL, ollama_payload)
            if result:
                return result
        except (urllib.error.URLError, OSError, ValueError):
            pass

    try:
        if selected is not None:
            base_url = selected.baseUrl
            api_key = selected.apiKey or cfg.official_api_key or ""
            model = selected.model
        else:
            base_url, api_key, model = resolve_official_provider(
                providers or [],
                cfg.official_api_key,
                fallback_base_url=cfg.official_base_url,
                fallback_model=cfg.official_model,
            )
    except ValueError:
        raise RuntimeError(
            f"没有可用的{label}模型：本地 Ollama 未启动，且未配置官方模型接入"
        ) from None

    url, headers, anthropic = chat_endpoint(base_url, api_key)
    upstream: dict[str, Any] = (
        {
            "model": model,
            "max_tokens": 4096,
            "system": system_prompt,
            "messages": [{"role": "user", "content": text}],
        }
        if anthropic
        else {"model": model, "stream": False, "messages": messages}
    )
    if json_mode and not anthropic and _supports_json_mode(base_url):
        upstream["response_format"] = {"type": "json_object"}
    try:
        result = _chat_completion_with_retry(url, upstream, headers)
        if result:
            return result
    except (urllib.error.URLError, OSError, ValueError):
        pass
    raise RuntimeError(f"没有可用的{label}模型：官方模型调用失败，请检查接入配置")


def _translate_text(
    text: str,
    target_lang: str,
    providers: Sequence[ProviderRead] | None = None,
    config: AppSettings | None = None,
) -> str:
    return _chat_with_fallback(
        TRANSLATE_SYSTEM.format(target_lang=target_lang), text, "翻译", providers, config
    )


def _generate_prompt(
    text: str,
    providers: Sequence[ProviderRead] | None = None,
    config: AppSettings | None = None,
    prefer_model: str = "",
) -> str:
    return _chat_with_fallback(
        PROMPT_SYSTEM, text, "提示词生成", providers, config, prefer_model=prefer_model
    )


def _normalize_ocr_text(value: str) -> str:
    return re.sub(r"[\s\W_]+", "", value).lower()


def _ocr_line_included(line: str, normalized_description: str) -> bool:
    if not line:
        return True
    if line in normalized_description:
        return True
    if len(line) >= 6 and line[:6] in normalized_description:
        return True
    chars = set(line)
    if len(chars) >= 4:
        covered = sum(1 for ch in chars if ch in normalized_description) / len(chars)
        if covered >= 0.85:
            return True
    return False


def _missing_ocr_text(description: str, ocr_text: str) -> str:
    """逐行判断 OCR 文字是否已出现在视觉描述中，只返回尚未覆盖的行。"""
    normalized_desc = _normalize_ocr_text(description)
    missing: list[str] = []
    for raw_line in ocr_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _ocr_line_included(_normalize_ocr_text(line), normalized_desc):
            continue
        missing.append(line)
    return "\n".join(missing)


def _ocr_already_included(description: str, ocr_text: str) -> bool:
    """忽略空白与标点差异，判断 OCR 文字是否已全部包含在视觉识别描述中。"""
    return not _missing_ocr_text(description, ocr_text)


def _image_parts(image: str) -> tuple[str, str, str]:
    """把图片地址/data URL 解析成 data URL、MIME 与纯 base64。"""
    data, mime = _load_image_bytes(image)
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}", mime, b64


VISION_MODEL_KEYWORDS = (
    "gpt-4o", "gpt-4.1", "gpt-4-turbo", "gpt-4-vision", "gpt-5", "o4-mini", "o3",
    "claude-3", "claude-4", "claude-sonnet", "claude-opus", "claude-haiku",
    "gemini", "qwen-vl", "qwen2-vl", "qwen2vl", "qwen2.5-vl", "qwen2.5vl", "qvq",
    "vision", "llava", "minicpm-v", "gemma3", "doubao-1.5-vision", "doubao-vision",
    "glm-4v", "glm-4.5v", "step-1v", "kimi-vl", "moondream", "bakllava", "pixtral",
    "mistral-small", "phi-3.5-vision", "internvl", "ui-tars",
)
VISION_MODEL_WORD = re.compile(r"(?<![a-z])vl(?![a-z])", re.IGNORECASE)


def _is_vision_model(model: str) -> bool:
    lowered = model.lower()
    return any(keyword in lowered for keyword in VISION_MODEL_KEYWORDS) or bool(
        VISION_MODEL_WORD.search(lowered)
    )


def _vision_candidates(
    providers: Sequence[ProviderRead] | None,
    config: AppSettings,
    prefer_model: str = "",
) -> list[tuple[str, str, str]]:
    """列出所有已配置的视觉调用候选：当前选中模型优先，其次视觉模型，避免卡在纯文本厂商。"""
    candidates: list[tuple[str, str, str]] = []
    local_model = _local_ollama_model(providers)
    if local_model and _is_vision_model(local_model):
        candidates.append((OLLAMA_CHAT_URL, "", local_model))

    official: list[tuple[str, str, str]] = []
    for item in providers or []:
        if item.type == "official" and item.baseUrl and item.model and (
            item.apiKey or config.official_api_key
        ):
            official.append((item.baseUrl, item.apiKey or config.official_api_key or "", item.model))
    if config.official_base_url and config.official_api_key and config.official_model:
        official.append((config.official_base_url, config.official_api_key, config.official_model))
    official.sort(
        key=lambda item: (
            not (
                prefer_model
                and item[2] == prefer_model
                and _is_vision_model(item[2])
            ),
            not _is_vision_model(item[2]),
        )
    )

    seen: set[tuple[str, str]] = {(base_url, model) for base_url, _, model in candidates}
    for base_url, api_key, model in official:
        key = (base_url, model)
        if key in seen:
            continue
        seen.add(key)
        candidates.append((base_url, api_key, model))
    return candidates


def _vision_once(
    base_url: str,
    api_key: str,
    model: str,
    data_url: str,
    mime: str,
    b64: str,
    system_prompt: str,
    user_prompt: str,
    json_mode: bool,
) -> str:
    if base_url == OLLAMA_CHAT_URL:
        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "messages": [{"role": "user", "content": user_prompt, "images": [b64]}],
        }
        if json_mode:
            payload["format"] = "json"
        return _chat_completion(OLLAMA_CHAT_URL, payload, timeout=VISION_TIMEOUT)

    url, headers, anthropic = chat_endpoint(base_url, api_key)
    if anthropic:
        upstream: dict[str, Any] = {
            "model": model,
            "max_tokens": 2048,
            "system": system_prompt,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": mime, "data": b64},
                        },
                        {"type": "text", "text": user_prompt},
                    ],
                }
            ],
        }
    else:
        upstream = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                },
            ],
        }
    if json_mode and not anthropic and _supports_json_mode(base_url):
        upstream["response_format"] = {"type": "json_object"}
    return _chat_completion_with_retry(url, upstream, headers, timeout=VISION_TIMEOUT)


def _vision_completion(
    image: str,
    system_prompt: str,
    user_prompt: str,
    label: str,
    providers: Sequence[ProviderRead] | None = None,
    config: AppSettings | None = None,
    json_mode: bool = False,
    prefer_model: str = "",
) -> str:
    """按视觉能力依次尝试所有可用模型，返回首个成功结果；全部失败时保留真实原因。"""
    cfg = config if isinstance(config, AppSettings) else get_settings()
    candidates = _vision_candidates(providers, cfg, prefer_model=prefer_model)
    if not candidates:
        raise RuntimeError(
            f"没有可用的{label}视觉模型：本地 Ollama 未启动，且未配置官方模型接入"
        )
    data_url, mime, b64 = _image_parts(image)
    errors: list[str] = []
    for base_url, api_key, model in candidates:
        try:
            result = _vision_once(
                base_url, api_key, model, data_url, mime, b64,
                system_prompt, user_prompt, json_mode,
            ).strip()
            if result:
                return result
            errors.append(f"{model} 返回空内容")
        except Exception as exc:  # noqa: BLE001 - 逐个尝试下一个候选模型
            errors.append(f"{model}：{_describe_upstream_error(exc)}")
    raise RuntimeError(f"没有可用的{label}视觉模型：{'；'.join(errors[:3])}")


def _recognize_image(
    image: str,
    providers: Sequence[ProviderRead] | None = None,
    config: AppSettings | None = None,
    prefer_model: str = "",
) -> str:
    """先让视觉模型识别图片内容，再据此生成提示词。"""
    return _vision_completion(
        image,
        VISION_RECOGNIZE_SYSTEM,
        "请详细识别这张图片的内容，包括主体、场景、可见文字、风格、色彩和构图。",
        "图片识别",
        providers,
        config,
        prefer_model=prefer_model,
    )


def _extract_source(image: str | None, text: str | None, empty_message: str) -> str:
    """从图片 OCR 或纯文本中解析待处理文本，并统一转换识别失败与空输入错误。"""
    source = text
    if image:
        try:
            source = extract_text(image)
        except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
            raise api_error(
                status.HTTP_502_BAD_GATEWAY,
                "OCR_UNAVAILABLE",
                "文字识别服务暂时不可用，请检查本地 OCR 模型",
                str(exc),
            ) from exc
    if not source or not source.strip():
        raise api_error(status.HTTP_400_BAD_REQUEST, "EMPTY_INPUT", empty_message)
    return source.strip()


@router.post("/ocr", response_model=OcrResponse)
def ocr(payload: OcrRequest) -> OcrResponse:
    try:
        return OcrResponse(text=extract_text(payload.image))
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "OCR_UNAVAILABLE",
            "文字识别服务暂时不可用，请检查本地 OCR 模型",
            str(exc),
        ) from exc


def _official_context(
    db: DBSession | None,
    config: AppSettings | None,
) -> tuple[list[ProviderRead], AppSettings]:
    providers, cfg, _model = _official_context_with_model(db, config)
    return providers, cfg


def _official_context_with_model(
    db: DBSession | None,
    config: AppSettings | None,
) -> tuple[list[ProviderRead], AppSettings, str]:
    cfg = config if isinstance(config, AppSettings) else get_settings()
    if not isinstance(db, DBSession):
        return [], cfg, ""
    try:
        settings = load_settings(db, cfg.api_token)
        return settings.general.providers, cfg, settings.model.model.strip()
    except Exception:  # noqa: BLE001 - 设置读取失败时沿用环境变量兜底
        return [], cfg, ""


@router.post("/translate", response_model=TranslateResponse)
def translate(
    payload: TranslateRequest,
    db: DBSession | None = Depends(get_session),
    config: AppSettings | None = Depends(get_settings),
) -> TranslateResponse:
    providers, cfg = _official_context(db, config)
    source = _extract_source(payload.image, payload.text, "未识别到可翻译的文字")
    try:
        translated = _translate_text(source, payload.target_lang, providers, cfg)
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "TRANSLATE_UNAVAILABLE",
            "没有可用的翻译模型：本地模型服务未启动或未配置官方模型接入",
            str(exc),
        ) from exc

    return TranslateResponse(text=translated, source_text=source)


def _parse_numbered_translations(output: str, expected: int) -> list[str] | None:
    """把「序号|译文」格式解析为与原文等长的列表。"""
    mapping: dict[int, str] = {}
    for line in output.splitlines():
        match = re.match(r"^\s*(\d+)\s*[|｜.、:：]\s*(.*)$", line.strip())
        if not match:
            continue
        index = int(match.group(1))
        if 0 <= index < expected:
            mapping[index] = match.group(2).strip()
    if len(mapping) == expected:
        return [mapping[index] for index in range(expected)]
    return None


@router.post("/translate-blocks", response_model=TranslateBlocksResponse)
def translate_blocks(
    payload: TranslateBlocksRequest,
    db: DBSession | None = Depends(get_session),
    config: AppSettings | None = Depends(get_settings),
) -> TranslateBlocksResponse:
    """按段批量翻译页面正文，返回与输入顺序和数量一致的结果。"""
    providers, cfg = _official_context(db, config)
    numbered = "\n".join(f"{index}|{text}" for index, text in enumerate(payload.blocks))
    try:
        output = _chat_with_fallback(
            TRANSLATE_BLOCKS_SYSTEM.format(target_lang=payload.target_lang),
            numbered,
            "翻译",
            providers,
            cfg,
        )
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "TRANSLATE_UNAVAILABLE",
            "没有可用的翻译模型：本地模型服务未启动或未配置官方模型接入",
            str(exc),
        ) from exc

    parsed = _parse_numbered_translations(output, len(payload.blocks))
    if parsed is None:
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        if len(lines) == len(payload.blocks):
            parsed = [re.sub(r"^\s*\d+\s*[|｜.、:：]\s*", "", line) for line in lines]
    if parsed is None:
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "TRANSLATE_UNAVAILABLE",
            "翻译结果与原文段落数量不一致，请重试",
            output[:200],
        )
    return TranslateBlocksResponse(blocks=parsed)


@router.post("/prompt", response_model=PromptResponse)
def prompt(
    payload: PromptRequest,
    db: DBSession | None = Depends(get_session),
    config: AppSettings | None = Depends(get_settings),
) -> PromptResponse:
    providers, cfg, prefer_model = _official_context_with_model(db, config)
    source = ""
    recognition_error = ""
    if payload.image:
        # 统一转成 data URL，避免视觉识别与 OCR 对同一图片重复下载
        try:
            image_data, mime = _load_image_bytes(payload.image)
            image_data_url = f"data:{mime};base64,{base64.b64encode(image_data).decode('ascii')}"
        except (ValueError, OSError, urllib.error.URLError) as exc:
            raise api_error(
                status.HTTP_400_BAD_REQUEST,
                "IMAGE_FETCH_FAILED",
                f"获取截图内容失败：{exc}",
            ) from exc
        # 先生成/识别图片内容：优先视觉模型识别，无法识别时回退本地 OCR 文字
        try:
            source = _recognize_image(
                image_data_url, providers, cfg, prefer_model=prefer_model
            ).strip()
        except Exception as exc:  # noqa: BLE001 - 视觉模型不可用时回退 OCR，但保留失败原因
            source = ""
            recognition_error = str(exc)
        try:
            ocr_text = extract_text(image_data_url).strip()
        except Exception:  # noqa: BLE001 - 无 OCR 时继续使用视觉识别结果
            ocr_text = ""
        if ocr_text:
            if source:
                missing = _missing_ocr_text(source, ocr_text)
                if missing:
                    source = f"{source}\n\n截图中的文字内容：\n{missing}"
            else:
                source = ocr_text
    elif payload.text:
        source = payload.text.strip()
    if not source:
        message = "未识别到可用于生成提示词的图片或文字"
        if recognition_error:
            message = f"图片内容识别失败：{recognition_error}；且未识别到截图文字"
        raise api_error(status.HTTP_400_BAD_REQUEST, "EMPTY_INPUT", message)
    try:
        generated = _generate_prompt(source, providers, cfg, prefer_model=prefer_model)
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "PROMPT_UNAVAILABLE",
            f"提示词生成失败，{_describe_upstream_error(exc)}",
            str(exc),
        ) from exc

    return PromptResponse(text=generated, source_text=source)


DEFAULT_ENHANCE_PROMPT = (
    "请提升这张图片的分辨率与画面清晰度，去除水印/角标和噪点，保持主体、构图和配色不变，以 PNG 格式输出。"
)
ENHANCE_PLAN_SYSTEM = (
    "你是图像处理规划助手。你会收到图片、图片元信息与用户需求。请先读取并理解图片内容，"
    "识别图片中的水印/角标位置，再只输出一个 JSON 对象："
    '{"description": "图片内容描述", "prompt": "用于重新生成高清无水印图片的详细中文提示词", '
    '"scale": 2或3或4, "sharpen": true或false, "denoise": true或false, '
    '"watermark": {"x": 0到1, "y": 0到1, "w": 0到1, "h": 0到1} 或 null, "reason": "简短中文说明"}。'
    "watermark 为归一化坐标（相对图片宽高的左上角与宽高），没有水印时输出 null，"
    "denoise 默认 false 避免模糊，默认放大 3 倍，不要输出 JSON 之外的文字。"
)
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def _load_image_bytes(image: str, referrer: str | None = None) -> tuple[bytes, str]:
    """把 http(s) 图片地址或 data URL 转成二进制与 MIME 类型。"""
    value = image.strip()
    if value.startswith("data:"):
        try:
            header, encoded = value.split(",", 1)
        except ValueError as exc:
            raise ValueError("图片 data URL 格式不正确") from exc
        mime = header[5:].split(";")[0] or "image/png"
        try:
            data = base64.b64decode(encoded)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("图片 base64 内容无法解析") from exc
        if len(data) > MAX_IMAGE_BYTES:
            raise ValueError("图片过大，无法处理")
        return data, mime
    if value.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(value)
        referer = ""
        if referrer:
            candidate = urllib.parse.urlparse(referrer.strip())
            if candidate.scheme in ("http", "https") and candidate.netloc:
                referer = referrer.strip()[:500]
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
            "Referer": referer or f"{parsed.scheme}://{parsed.netloc}/",
        }
        request = urllib.request.Request(value, headers=headers)
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(MAX_IMAGE_BYTES + 1)
            if len(data) > MAX_IMAGE_BYTES:
                raise ValueError("图片过大，无法处理")
            mime = response.headers.get_content_type() or mimetypes.guess_type(value)[0] or "image/png"
            return data, mime
    raise ValueError("不支持的图片地址，请使用页面图片链接或 data URL")


def _collect_watermarks(
    plan: dict[str, object],
    image_data_url: str,
    info: dict[str, object],
) -> list[tuple[float, float, float, float]]:
    """合并视觉模型给出的水印框与 OCR 明确关键词命中的区域。"""
    boxes: list[tuple[float, float, float, float]] = []
    raw = plan.get("watermark")
    if isinstance(raw, tuple) and len(raw) == 4:
        boxes.append(raw)
    elif isinstance(raw, list):
        boxes.extend(item for item in raw if isinstance(item, tuple) and len(item) == 4)
    boxes.extend(_detect_watermark_by_ocr(image_data_url, info))
    return boxes


WATERMARK_KEYWORDS = (
    "水印",
    "©",
    "版权",
    "shutterstock",
    "getty",
    "alamy",
    "dreamstime",
    "pngtree",
    "123rf",
    "depositphotos",
    "视觉中国",
    "微博",
    "小红书",
    "抖音",
)


WATERMARK_MAX_TEXT_LENGTH = 24
WATERMARK_MAX_AREA_RATIO = 0.06
WATERMARK_EDGE_MARGIN = 0.25


def _is_watermark_region(
    x0: float, y0: float, x1: float, y1: float, width: int, height: int
) -> bool:
    """水印通常位于图片边缘且区域较小；正文里的平台名/版权词不应被误判。"""
    area_ratio = max(0.0, x1 - x0) * max(0.0, y1 - y0) / (width * height)
    if area_ratio > WATERMARK_MAX_AREA_RATIO:
        return False
    cx = (x0 + x1) / 2 / width
    cy = (y0 + y1) / 2 / height
    return (
        cx <= WATERMARK_EDGE_MARGIN
        or cx >= 1 - WATERMARK_EDGE_MARGIN
        or cy <= 0.2
        or cy >= 0.8
    )


def _detect_watermark_by_ocr(image: str, info: dict[str, object]) -> list[tuple[float, float, float, float]]:
    """仅在图片边缘小区域命中明确水印关键词时返回区域，避免误擦正文或大面积内容。"""
    width = int(info.get("width") or 0)
    height = int(info.get("height") or 0)
    if width <= 0 or height <= 0:
        return []
    try:
        lines = extract_lines(image)
    except Exception:  # noqa: BLE001 - OCR 不可用时跳过水印定位
        return []
    boxes: list[tuple[float, float, float, float]] = []
    margin = 4
    for line in lines:
        text = str(line.get("text") or "").strip().lower()
        if not text or len(text) > WATERMARK_MAX_TEXT_LENGTH:
            continue
        if not any(word in text for word in WATERMARK_KEYWORDS):
            continue
        x0, y0 = float(line["x0"]), float(line["y0"])
        x1, y1 = float(line["x1"]), float(line["y1"])
        if not _is_watermark_region(x0, y0, x1, y1, width, height):
            continue
        boxes.append(
            (
                max(0.0, (x0 - margin) / width),
                max(0.0, (y0 - margin) / height),
                min(1.0, (x1 + margin) / width),
                min(1.0, (y1 + margin) / height),
            )
        )
    return boxes


def _plan_enhancement(
    info: dict[str, object],
    prompt: str,
    image: str,
    providers: Sequence[ProviderRead] | None,
    config: AppSettings | None,
    prefer_model: str = "",
) -> dict[str, object]:
    """模型读取图片并制定工具参数（含放大倍率与水印位置）；不可用时回退默认参数。"""
    user_prompt = json.dumps({"image": info, "request": prompt}, ensure_ascii=False)
    try:
        output = _vision_completion(
            image,
            ENHANCE_PLAN_SYSTEM,
            user_prompt,
            "图片修复规划",
            providers,
            config,
            json_mode=True,
            prefer_model=prefer_model,
        )
        return parse_enhance_plan(output)
    except Exception:  # noqa: BLE001 - 视觉模型不可用时改用文本规划或默认参数
        pass
    try:
        output = _chat_with_fallback(
            ENHANCE_PLAN_SYSTEM,
            user_prompt,
            "图片修复规划",
            providers,
            config,
            json_mode=True,
            prefer_model=prefer_model,
        )
    except Exception:  # noqa: BLE001 - 模型不可用时仍可用默认本地工具处理
        return parse_enhance_plan("")
    # 文本模型看不到图片，不接受其猜测的水印位置，避免误糊大片画面
    plan = parse_enhance_plan(output)
    plan["watermark"] = None
    return plan


IMAGE_MODEL_KEYWORDS = ("image", "dall-e", "flux", "stable-diffusion", "sdxl", "imagen", "seedream")


def _encode_multipart(
    fields: dict[str, str],
    files: list[tuple[str, str, str, bytes]],
) -> tuple[bytes, str]:
    boundary = f"----ai-kb-assistant-{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    for name, filename, mime, data in files:
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _pick_image_model(
    payload: ImageEnhanceRequest,
    providers: Sequence[ProviderRead] | None,
    config: AppSettings,
    override: str = "",
) -> str:
    """只有显式配置了图片重绘模型时才启用 AI 重绘，避免误用聊天模型产生费用。"""
    if (payload.model or "").strip():
        return str(payload.model).strip()
    if (override or "").strip():
        return str(override).strip()
    if (config.official_image_model or "").strip():
        return str(config.official_image_model).strip()
    return ""


def _resolve_image_endpoint(
    providers: Sequence[ProviderRead] | None,
    config: AppSettings,
    image_model: str,
    preferred_provider_id: str = "",
) -> tuple[str, str] | None:
    """解析图片模型使用的服务地址与 Key，设置页显式选择的提供商优先于环境变量兜底。"""
    candidates = list(providers or [])
    if preferred_provider_id:
        preferred = next(
            (item for item in candidates if item.id == preferred_provider_id), None
        )
        if preferred is not None and preferred.baseUrl and (
            preferred.apiKey or config.official_api_key
        ):
            return (
                preferred.baseUrl.rstrip("/"),
                preferred.apiKey or config.official_api_key or "",
            )
    if config.official_image_base_url and (
        config.official_image_api_key or config.official_api_key
    ):
        return (
            config.official_image_base_url.rstrip("/"),
            config.official_image_api_key or config.official_api_key or "",
        )
    lowered_model = image_model.lower()
    if lowered_model.startswith(("gpt-image", "dall-e")):
        preferred = next(
            (
                item
                for item in candidates
                if "api.openai.com" in item.baseUrl.lower()
                and (item.apiKey or config.official_api_key)
            ),
            None,
        )
        if preferred is not None:
            return preferred.baseUrl.rstrip("/"), preferred.apiKey or config.official_api_key or ""
    preferred = next(
        (
            item
            for item in candidates
            if any(keyword in item.model.lower() for keyword in IMAGE_MODEL_KEYWORDS)
            and (item.apiKey or config.official_api_key)
        ),
        None,
    )
    if preferred is not None:
        return preferred.baseUrl.rstrip("/"), preferred.apiKey or config.official_api_key or ""
    # 仅在明确的图片厂商/图片模型渠道中选择，绝不回退到聊天厂商地址
    exact = next(
        (
            item
            for item in candidates
            if item.baseUrl
            and item.model.lower() == image_model.lower()
            and (item.apiKey or config.official_api_key)
        ),
        None,
    )
    if exact is not None:
        return exact.baseUrl.rstrip("/"), exact.apiKey or config.official_api_key or ""
    return None


def _parse_generated_image(body: dict[str, Any]) -> bytes | None:
    data = body.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    item = data[0]
    encoded = item.get("b64_json")
    if isinstance(encoded, str) and encoded:
        return base64.b64decode(encoded)
    url = item.get("url")
    if isinstance(url, str) and url.startswith(("http://", "https://")):
        request = urllib.request.Request(url, headers={"User-Agent": "ai-kb-assistant"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read(MAX_IMAGE_BYTES + 1)
    return None


def _regenerate_with_model(
    image_bytes: bytes,
    mime: str,
    plan: dict[str, object],
    payload: ImageEnhanceRequest,
    providers: Sequence[ProviderRead] | None,
    config: AppSettings | None,
    image_model_override: str = "",
    image_provider_override: str = "",
    errors: list[str] | None = None,
) -> bytes | None:
    """用支持图像重绘的模型读取内容后重新生成高清无水印图片；不支持时返回 None。"""
    cfg = config if isinstance(config, AppSettings) else get_settings()
    image_model = _pick_image_model(payload, providers, cfg, image_model_override)
    if not image_model:
        return None
    endpoint = _resolve_image_endpoint(
        providers, cfg, image_model, image_provider_override
    )
    if endpoint is None:
        if errors is not None:
            errors.append(
                f"未找到图片模型 {image_model} 对应的图片服务，请在设置页选择图片服务提供商或配置独立图像服务地址"
            )
        return None
    base_url, api_key = endpoint
    model = image_model
    if not api_key or "api.anthropic.com" in base_url:
        return None

    description = str(plan.get("description") or "").strip()
    prompt = str(plan.get("prompt") or "").strip() or (
        f"根据原图内容重新生成高清图片：{description or DEFAULT_ENHANCE_PROMPT}。"
        "保持主体、构图和配色一致，彻底去除所有水印和角标，提升细节清晰度。"
    )
    if "水印" not in prompt:
        prompt = f"{prompt}，去除水印和角标，保持主体内容一致"
    root = base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {api_key}"}
    ext = "jpg" if mime in ("image/jpeg", "image/jpg") else "png"

    def attempt(use_edits: bool, include_response_format: bool) -> bytes | None:
        label = "图像编辑" if use_edits else "图像生成"
        fields = {"model": model, "prompt": prompt, "n": "1"}
        if include_response_format:
            fields["response_format"] = "b64_json"
        if use_edits:
            body, content_type = _encode_multipart(
                fields, [("image", f"source.{ext}", mime or "image/png", image_bytes)]
            )
            request = urllib.request.Request(
                f"{root}/images/edits",
                data=body,
                headers={"Content-Type": content_type, **headers},
                method="POST",
            )
        else:
            json_body: dict[str, Any] = {"model": model, "prompt": prompt, "n": 1}
            if include_response_format:
                json_body["response_format"] = "b64_json"
            request = urllib.request.Request(
                f"{root}/images/generations",
                data=json.dumps(json_body).encode("utf-8"),
                headers={"Content-Type": "application/json", **headers},
                method="POST",
            )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                result = _parse_generated_image(json.loads(response.read().decode("utf-8")))
                if result and 0 < len(result) <= MAX_IMAGE_BYTES:
                    return result
            if errors is not None:
                errors.append(f"{label}接口未返回可用图片")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            if errors is not None:
                errors.append(f"{label}接口 HTTP {exc.code}：{_brief_http_error(raw)}")
            if exc.code in (400, 422) and include_response_format:
                return attempt(use_edits, False)
        except (urllib.error.URLError, OSError, ValueError, TypeError) as exc:
            if errors is not None:
                errors.append(f"{label}接口不可用：{type(exc).__name__}")
        return None

    # 优先走图像编辑接口，在保留原图内容的基础上重绘；不支持 response_format 时自动重试
    result = attempt(True, True)
    if result is not None:
        return result
    # 部分兼容接口只提供文生图：用模型读取的内容描述重新生成
    return attempt(False, True)


@router.post("/image-enhance", response_model=ImageEnhanceResponse)
def image_enhance(
    payload: ImageEnhanceRequest,
    db: DBSession = Depends(get_session),
    config: AppSettings = Depends(get_settings),
) -> ImageEnhanceResponse:
    """模型读取图片内容后重绘或本地工具处理，输出高分辨率无水印 PNG。"""
    cfg = config if isinstance(config, AppSettings) else get_settings()
    providers: list[ProviderRead] = []
    prefer_model = ""
    db_image_model = ""
    db_image_provider = ""
    if isinstance(db, DBSession):
        try:
            settings = load_settings(db, cfg.api_token)
            providers = settings.general.providers
            prefer_model = settings.model.model.strip()
            db_image_model = settings.general.imageModel
            db_image_provider = settings.general.imageProviderId
        except Exception:  # noqa: BLE001 - 读取设置失败时使用环境变量配置
            providers = []
    prompt = (payload.prompt or "").strip() or DEFAULT_ENHANCE_PROMPT
    try:
        image_bytes, mime = _load_image_bytes(payload.image, referrer=payload.referrer)
    except (ValueError, OSError, urllib.error.URLError) as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "IMAGE_FETCH_FAILED",
            f"获取页面图片失败：{exc}",
        ) from exc
    if mime.lower().startswith("image/svg") or b"<svg" in image_bytes[:512].lower():
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "IMAGE_ENHANCE_FAILED",
            "暂不支持 SVG 矢量图片，请使用 PNG/JPG/WebP 等位图",
        )
    image_data_url = f"data:{mime};base64,{base64.b64encode(image_bytes).decode('ascii')}"

    warnings: list[str] = []
    method = "local-lanczos"
    source_width = 0
    scale = DEFAULT_SCALE
    enhance_report: dict[str, object] = {}
    try:
        info = inspect_image(image_bytes)
        plan = _plan_enhancement(
            info, prompt, image_data_url, providers, cfg, prefer_model=prefer_model
        )
        source_width = int(info.get("width") or 0)
        source_height = int(info.get("height") or 0)
        scale = int(plan["scale"])
        redraw_errors: list[str] = []
        regenerated = _regenerate_with_model(
            image_bytes,
            mime,
            plan,
            payload,
            providers,
            cfg,
            image_model_override=db_image_model,
            image_provider_override=db_image_provider,
            errors=redraw_errors,
        )
        if regenerated is not None:
            method = "ai-redraw"
            enhanced, width, height = finalize_generated_image(
                regenerated,
                source_width,
                source_height,
                sharpen=bool(plan["sharpen"]),
                sr_model_path=cfg.local_sr_model_path,
                sr_model_url=cfg.local_sr_model_url,
            )
        else:
            if redraw_errors:
                warnings.append(f"图片重绘未启用（{redraw_errors[-1]}），已改用本地修复")
            watermarks = _collect_watermarks(plan, image_data_url, info)
            reset_super_resolution_status()
            enhanced, width, height = enhance_image(
                image_bytes,
                scale=scale,
                sharpen=bool(plan["sharpen"]),
                denoise=bool(plan.get("denoise", False)),
                watermark=watermarks or None,
                use_local_ai=True,
                sr_model_path=cfg.local_sr_model_path,
                sr_model_url=cfg.local_sr_model_url,
                report=enhance_report,
            )
            if enhance_report.get("clamped"):
                actual_scale = float(enhance_report.get("effective_scale") or scale)
                warnings.append(
                    f"输出像素超过上限（约 {MAX_IMAGE_PIXELS // 10000} 万像素），"
                    f"实际放大倍率已收窄为约 {actual_scale:.2f} 倍"
                )
            sr_status = last_super_resolution_status()
            if sr_status.get("used") == "true":
                method = "local-ai-sr"
            else:
                reason = sr_status.get("reason") or "本地 AI 超分模型不可用"
                warnings.append(f"未使用本地 AI 超分：{reason}（当前为 Lanczos 放大）")
    except ValueError as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "IMAGE_ENHANCE_FAILED",
            str(exc),
        ) from exc
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "IMAGE_ENHANCE_FAILED",
            "图片高清修复失败，请稍后重试",
            str(exc),
        ) from exc

    if method in ("local-ai-sr", "local-lanczos") and source_width > 0:
        scale = max(1, round(width / source_width))
    source_name = (payload.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    stem = source_name.rsplit(".", 1)[0].strip() if "." in source_name else source_name.strip()
    stem = re.sub(r'[\\/:*?"<>|\s]+', "_", stem).strip("._")
    filename = (
        f"{stem[:60]}-enhanced.png"
        if stem
        else f"ai-enhance-{int(time.time())}.png"
    )
    download_url = _store_enhance_file(enhanced, filename)
    data_url = (
        f"data:image/png;base64,{base64.b64encode(enhanced).decode('ascii')}"
        if payload.includeImage or download_url is None
        else ""
    )
    return ImageEnhanceResponse(
        image=data_url,
        prompt=prompt,
        filename=filename,
        scale=scale,
        width=width,
        height=height,
        method=method,
        warning="；".join(warnings) or None,
        downloadUrl=download_url,
    )
