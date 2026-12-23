"""工具路由：截图取字、翻译、文件上传与联网搜索。"""

import json
import urllib.error
import urllib.request
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from ...config import get_settings
from ...core.ocr import extract_text
from ...schemas import OcrRequest, OcrResponse, TranslateRequest, TranslateResponse
from ..deps import verify_api_token

router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(verify_api_token)])

OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
DEEPSEEK_CHAT_URL = "https://api.deepseek.com/chat/completions"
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

    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message", {})
        return str(message.get("content", "")).strip()
    message = body.get("message", {})
    return str(message.get("content", "")).strip()


def _translate_text(text: str, target_lang: str) -> str:
    """优先本地 Ollama；不可用时退回已配置的官方 DeepSeek API。"""
    messages = [
        {
            "role": "system",
            "content": (
                f"你是专业翻译助手。请把用户提供的文本准确、通顺地翻译成{target_lang}，"
                "只输出译文，不要添加解释、注释或原文。"
            ),
        },
        {"role": "user", "content": text},
    ]
    errors: list[str] = []

    try:
        result = _chat_completion(
            OLLAMA_CHAT_URL,
            {"model": DEFAULT_MODEL, "stream": False, "messages": messages},
        )
        if result:
            return result
    except (urllib.error.URLError, OSError, ValueError) as exc:
        errors.append(f"本地 Ollama: {exc}")

    api_key = get_settings().deepseek_api_key
    if api_key:
        try:
            result = _chat_completion(
                DEEPSEEK_CHAT_URL,
                {"model": DEFAULT_MODEL, "stream": False, "messages": messages},
                {"Authorization": f"Bearer {api_key}"},
            )
            if result:
                return result
        except (urllib.error.URLError, OSError, ValueError) as exc:
            errors.append(f"官方 API: {exc}")
    else:
        errors.append("未配置 DEEPSEEK_API_KEY")

    raise RuntimeError("；".join(errors))


@router.post("/ocr", response_model=OcrResponse)
def ocr(payload: OcrRequest) -> OcrResponse:
    try:
        return OcrResponse(text=extract_text(payload.image))
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"OCR_UNAVAILABLE: {exc}",
        ) from exc


@router.post("/translate", response_model=TranslateResponse)
def translate(payload: TranslateRequest) -> TranslateResponse:
    source = payload.text
    if payload.image:
        try:
            source = extract_text(payload.image)
        except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"OCR_UNAVAILABLE: {exc}",
            ) from exc

    if not source or not source.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="未提供可识别或翻译的文本",
        )

    source = source.strip()
    try:
        translated = _translate_text(source, payload.target_lang)
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"TRANSLATE_UNAVAILABLE: {exc}",
        ) from exc

    return TranslateResponse(text=translated, source_text=source)
