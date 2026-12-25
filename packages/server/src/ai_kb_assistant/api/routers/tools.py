"""工具路由：截图取字、翻译、文件上传与联网搜索。"""

import json
import urllib.error
import urllib.request
from typing import Any

from fastapi import APIRouter, Depends, status

from ...config import get_settings
from ...core.ocr import extract_text
from ...schemas import (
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
    try:
        result = _chat_completion(
            OLLAMA_CHAT_URL,
            {"model": DEFAULT_MODEL, "stream": False, "messages": messages},
        )
        if result:
            return result
    except (urllib.error.URLError, OSError, ValueError):
        pass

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
        except (urllib.error.URLError, OSError, ValueError):
            pass
        reason = "，官方 API 调用失败"
    else:
        reason = "，且未配置 DEEPSEEK_API_KEY"

    raise RuntimeError(
        "没有可用的翻译模型：本地 Ollama 未启动或未安装 deepseek-chat" + reason
    )


PROMPT_SYSTEM = (
    "你是专业的 AI 提示词工程师。请根据用户提供的截图文字内容，提炼核心需求，"
    "生成一段清晰、具体、可直接使用的中文提示词。只输出提示词正文，不要解释、不要加标题。"
)


def _generate_prompt(text: str) -> str:
    """根据截图识别出的文本生成提示词，优先本地 Ollama，不可用时退回官方 API。"""
    messages = [
        {"role": "system", "content": PROMPT_SYSTEM},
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
        except (urllib.error.URLError, OSError, ValueError):
            pass
        reason = "，官方 API 调用失败"
    else:
        reason = "，且未配置 DEEPSEEK_API_KEY"

    raise RuntimeError("没有可用的提示词生成模型：本地 Ollama 未启动或未安装 deepseek-chat" + reason)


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


@router.post("/translate", response_model=TranslateResponse)
def translate(payload: TranslateRequest) -> TranslateResponse:
    source = payload.text
    if payload.image:
        try:
            source = extract_text(payload.image)
        except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
            raise api_error(
                status.HTTP_502_BAD_GATEWAY,
                "OCR_UNAVAILABLE",
                "文字识别服务暂时不可用，请检查本地 OCR 模型",
                str(exc),
            ) from exc

    if not source or not source.strip():
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_INPUT",
            "未识别到可翻译的文字",
        )

    source = source.strip()
    try:
        translated = _translate_text(source, payload.target_lang)
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "TRANSLATE_UNAVAILABLE",
            "没有可用的翻译模型：本地模型服务未启动或未安装所需模型，且未配置官方 API 密钥",
            str(exc),
        ) from exc

    return TranslateResponse(text=translated, source_text=source)


@router.post("/prompt", response_model=PromptResponse)
def prompt(payload: PromptRequest) -> PromptResponse:
    source = payload.text
    if payload.image:
        try:
            source = extract_text(payload.image)
        except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
            raise api_error(
                status.HTTP_502_BAD_GATEWAY,
                "OCR_UNAVAILABLE",
                "文字识别服务暂时不可用，请检查本地 OCR 模型",
                str(exc),
            ) from exc

    if not source or not source.strip():
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_INPUT",
            "未识别到可用于生成提示词的文字",
        )

    source = source.strip()
    try:
        generated = _generate_prompt(source)
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise api_error(
            status.HTTP_502_BAD_GATEWAY,
            "PROMPT_UNAVAILABLE",
            "没有可用的提示词生成模型：本地模型服务未启动或未安装所需模型，且未配置官方 API 密钥",
            str(exc),
        ) from exc

    return PromptResponse(text=generated, source_text=source)
