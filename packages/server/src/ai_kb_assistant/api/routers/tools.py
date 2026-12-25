"""工具路由：截图取字、翻译、文件上传与联网搜索。"""

import base64
import json
import mimetypes
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, Depends, status
from sqlmodel import Session as DBSession

from ...config import Settings as AppSettings
from ...config import get_settings
from ...core.llm import chat_endpoint, resolve_official_provider
from ...core.ocr import extract_text
from ...core.settings import load_settings
from ...db.session import get_session
from ...schemas import (
    ImageEnhanceRequest,
    ProviderRead,
    ImageEnhanceResponse,
    OcrRequest,
    OcrResponse,
    PromptRequest,
    PromptResponse,
    TranslateRequest,
    TranslateResponse,
)
from ..deps import verify_api_token
from ..errors import api_error

router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(verify_api_token)])

OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_MODEL = "deepseek-chat"
TRANSLATE_TIMEOUT = 20


def _chat_completion(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> str:
    """调用 OpenAI 兼容的 chat 接口，返回纯文本内容。"""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TRANSLATE_TIMEOUT) as response:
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
PROMPT_SYSTEM = (
    "你是专业的 AI 提示词工程师。请根据用户提供的截图文字内容，提炼核心需求，"
    "生成一段清晰、具体、可直接使用的中文提示词。只输出提示词正文，不要解释、不要加标题。"
)


def _chat_with_fallback(
    system_prompt: str,
    text: str,
    label: str,
    providers: Sequence[ProviderRead] | None = None,
    config: AppSettings | None = None,
) -> str:
    """优先本地 Ollama；不可用时退回设置页配置的官方厂商或环境变量兜底接入。"""
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": text},
    ]
    try:
        result = _chat_completion(
            OLLAMA_CHAT_URL,
            {"model": DEFAULT_MODEL, "stream": False, "messages": messages},
        )
        if result:
            return result
    except (urllib.error.URLError, OSError, ValueError):
        pass

    cfg = config if isinstance(config, AppSettings) else get_settings()
    try:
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
    try:
        result = _chat_completion(url, upstream, headers)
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
) -> str:
    return _chat_with_fallback(PROMPT_SYSTEM, text, "提示词生成", providers, config)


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
    cfg = config if isinstance(config, AppSettings) else get_settings()
    providers = load_settings(db, cfg.api_token).general.providers if isinstance(db, DBSession) else []
    return providers, cfg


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


@router.post("/prompt", response_model=PromptResponse)
def prompt(
    payload: PromptRequest,
    db: DBSession | None = Depends(get_session),
    config: AppSettings | None = Depends(get_settings),
) -> PromptResponse:
    providers, cfg = _official_context(db, config)
    source = _extract_source(payload.image, payload.text, "未识别到可用于生成提示词的文字")
    try:
        generated = _generate_prompt(source, providers, cfg)
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "PROMPT_UNAVAILABLE",
            "没有可用的提示词生成模型：本地模型服务未启动或未配置官方模型接入",
            str(exc),
        ) from exc

    return PromptResponse(text=generated, source_text=source)


DEFAULT_ENHANCE_PROMPT = (
    "请对这张图片进行高清修复：大幅提升分辨率与画面清晰度，保持主体、构图和配色不变，"
    "自然去除画面中的水印、logo 和多余文字，输出高质量图片。"
)
MAX_IMAGE_BYTES = 20 * 1024 * 1024
IMAGE_ENHANCE_TIMEOUT = 180


def _load_image_bytes(image: str) -> tuple[bytes, str]:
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
        request = urllib.request.Request(value, headers={"User-Agent": "ai-kb-assistant"})
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(MAX_IMAGE_BYTES + 1)
            if len(data) > MAX_IMAGE_BYTES:
                raise ValueError("图片过大，无法处理")
            mime = response.headers.get_content_type() or mimetypes.guess_type(value)[0] or "image/png"
            return data, mime
    raise ValueError("不支持的图片地址，请使用页面图片链接或 data URL")


def _encode_multipart(fields: list[tuple[str, str]], file_field: tuple[str, str, str, bytes]) -> tuple[bytes, str]:
    boundary = f"----aiassistant{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    name, filename, mime, data = file_field
    chunks.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
            f'filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'
        ).encode("utf-8")
        + data
        + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _call_image_model(
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    image_bytes: bytes,
    mime: str,
) -> str:
    """调用 OpenAI 兼容的图片编辑接口（/images/edits），返回图片 data URL 或 URL。"""
    extension = "png" if "png" in mime else "jpg"
    body, content_type = _encode_multipart(
        [
            ("model", model),
            ("prompt", prompt),
            ("response_format", "b64_json"),
        ],
        ("image", f"image.{extension}", mime, image_bytes),
    )
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/images/edits",
        data=body,
        headers={
            "Content-Type": content_type,
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=IMAGE_ENHANCE_TIMEOUT) as response:
        payload = json.loads(response.read().decode("utf-8"))
    items = payload.get("data")
    if not isinstance(items, list) or not items:
        raise RuntimeError("图片修复模型未返回图片结果")
    first = items[0]
    if not isinstance(first, dict):
        raise RuntimeError("图片修复模型返回格式不正确")
    b64 = first.get("b64_json")
    if isinstance(b64, str) and b64:
        return f"data:{mime};base64,{b64}"
    url = first.get("url")
    if isinstance(url, str) and url:
        return url
    raise RuntimeError("图片修复模型返回结果缺少图片内容")


@router.post("/image-enhance", response_model=ImageEnhanceResponse)
def image_enhance(
    payload: ImageEnhanceRequest,
    db: DBSession = Depends(get_session),
    config: AppSettings = Depends(get_settings),
) -> ImageEnhanceResponse:
    """根据默认提示词提升图片分辨率并去除水印，返回修复后的图片。"""
    settings = load_settings(db, config.api_token)
    providers = settings.general.providers
    chosen = None
    if payload.model:
        chosen = next((item for item in providers if item.model == payload.model), None)
    if chosen is None:
        chosen = next(
            (
                item
                for item in providers
                if item.type == "official" and item.baseUrl and (item.apiKey or config.official_api_key)
            ),
            None,
        )
    if chosen is None:
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "IMAGE_ENHANCE_UNAVAILABLE",
            "未配置可用的图片修复模型，请在设置页配置支持图片编辑的官方 API 接入",
        )
    api_key = chosen.apiKey or (config.official_api_key if chosen.type == "official" else "")
    model = payload.model or chosen.model or "gpt-image-1"
    prompt = (payload.prompt or "").strip() or DEFAULT_ENHANCE_PROMPT
    try:
        image_bytes, mime = _load_image_bytes(payload.image)
    except (ValueError, OSError, urllib.error.URLError) as exc:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "IMAGE_FETCH_FAILED",
            f"获取页面图片失败：{exc}",
        ) from exc
    try:
        enhanced = _call_image_model(
            chosen.baseUrl, api_key, model, prompt, image_bytes, mime
        )
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:  # noqa: BLE001
            detail = ""
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "IMAGE_ENHANCE_UNAVAILABLE",
            "图片修复模型调用失败，请确认接入支持图片编辑且模型可用"
            + (f"（HTTP {exc.code}）" if exc.code else ""),
            detail or str(exc),
        ) from exc
    except (urllib.error.URLError, OSError, ValueError, RuntimeError) as exc:
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "IMAGE_ENHANCE_UNAVAILABLE",
            "图片修复模型调用失败，请确认模型服务可用后重试",
            str(exc),
        ) from exc
    return ImageEnhanceResponse(
        image=enhanced,
        prompt=prompt,
        filename=f"ai-enhance-{int(time.time())}.png",
    )
