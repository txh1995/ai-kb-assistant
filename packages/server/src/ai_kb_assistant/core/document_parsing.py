"""模型厂商原生文档解析适配器。

按提供商类型与模型能力把文件上传到厂商解析接口，返回提取后的文本；
不支持或解析失败时由调用方回退到本地解析器。
"""

import base64
import json
import logging
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

from ..config import Settings
from ..schemas.settings import ProviderRead
from .documents import extract_document_text

logger = logging.getLogger(__name__)

PARSE_PROMPT = (
    "请完整提取并转写文档的全部内容，保持原有标题、段落、列表和表格顺序，输出 Markdown；"
    "不要总结、不要省略、不要添加解释。"
)

_VENDOR_EXTENSIONS: dict[str, set[str]] = {
    "deepseek": {"pdf", "doc", "docx", "ppt", "pptx"},
    "openai": {
        "pdf",
        "doc",
        "docx",
        "ppt",
        "pptx",
        "xls",
        "xlsx",
        "csv",
        "tsv",
        "txt",
        "md",
        "json",
        "html",
    },
    "anthropic": {"pdf", "txt", "md", "csv", "json"},
    "gemini": {"pdf"},
    "moonshot": {
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "txt",
        "md",
        "csv",
        "json",
        "html",
        "epub",
        "mobi",
    },
    "zhipu": {
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "txt",
        "md",
        "csv",
    },
    "dashscope": {
        "pdf",
        "docx",
        "xlsx",
        "txt",
        "md",
        "csv",
        "json",
        "epub",
        "mobi",
    },
    "ark": {"pdf"},
}


def detect_vendor(provider: ProviderRead | object) -> str | None:
    base_url = str(getattr(provider, "baseUrl", "") or "").lower()
    name = str(getattr(provider, "name", "") or "").lower()
    if "api.deepseek.com" in base_url or "deepseek" in name:
        return "deepseek"
    if "api.openai.com" in base_url:
        return "openai"
    if "anthropic.com" in base_url:
        return "anthropic"
    if "generativelanguage.googleapis.com" in base_url:
        return "gemini"
    if "moonshot" in base_url or "kimi" in name:
        return "moonshot"
    if "bigmodel.cn" in base_url:
        return "zhipu"
    if "dashscope" in base_url or "aliyuncs.com" in base_url:
        return "dashscope"
    if "ark.cn-beijing.volces.com" in base_url or "doubao" in name or "豆包" in name:
        return "ark"
    return None


def native_document_supported(
    provider: ProviderRead | object | None,
    filename: str,
    mode: str = "auto",
) -> bool:
    if mode not in ("auto", "api") or provider is None:
        return False
    if getattr(provider, "type", "") != "official":
        return False
    vendor = detect_vendor(provider)
    if vendor is None:
        return False
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return extension in _VENDOR_EXTENSIONS.get(vendor, set())


def _api_key(provider: ProviderRead, config: Settings) -> str:
    return provider.apiKey or config.official_api_key or ""


def _encode_multipart(
    fields: list[tuple[str, str]],
    file_field: str,
    filename: str,
    mime: str,
    data: bytes,
) -> tuple[bytes, str]:
    boundary = f"----ai-kb-doc-{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    chunks.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
    )
    chunks.append(data)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _upload_multipart(
    url: str,
    headers: dict[str, str],
    fields: list[tuple[str, str]],
    filename: str,
    mime: str,
    data: bytes,
    timeout: int = 120,
) -> dict[str, Any]:
    body, content_type = _encode_multipart(fields, "file", filename, mime, data)
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": content_type, **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _post_json(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int = 120,
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _get_bytes(url: str, headers: dict[str, str], timeout: int = 120) -> bytes:
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _get_json(url: str, headers: dict[str, str], timeout: int = 60) -> dict[str, Any]:
    return json.loads(_get_bytes(url, headers, timeout).decode("utf-8"))


def _content_text(body: dict[str, Any]) -> str:
    """从 OpenAI 兼容 chat/completions 响应中提取文本。"""
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            return "".join(
                str(block.get("text", ""))
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ).strip()
    message = body.get("message") or {}
    return str(message.get("content") or "").strip()


def _responses_text(body: dict[str, Any]) -> str:
    direct = body.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    chunks: list[str] = []
    for item in body.get("output") or []:
        if not isinstance(item, dict):
            continue
        for part in item.get("content") or []:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                chunks.append(part["text"])
    return "\n".join(chunks).strip()


def _anthropic_text(body: dict[str, Any]) -> str:
    chunks: list[str] = []
    for block in body.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            chunks.append(str(block.get("text") or ""))
    return "\n".join(chunks).strip()


def _parse_json_or_text(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace").strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        return text
    if isinstance(parsed, dict) and isinstance(parsed.get("content"), str):
        return parsed["content"].strip()
    return text


def _parse_deepseek(
    provider: ProviderRead,
    config: Settings,
    filename: str,
    mime: str,
    data: bytes,
    rich_layout: bool = True,
) -> str:
    root = provider.baseUrl.rstrip("/").removesuffix("/v1")
    headers = {"Authorization": f"Bearer {_api_key(provider, config)}"}
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    # 开启富布局时 PDF/PPT 保留图表与版式，否则只提取文字
    purpose = (
        "rich_layout_recognition"
        if rich_layout and extension in ("pdf", "ppt", "pptx")
        else "text_recognition"
    )
    uploaded = _upload_multipart(
        f"{root}/files",
        headers,
        [("purpose", purpose)],
        filename,
        mime,
        data,
    )
    file_id = str(uploaded.get("id") or "")
    if not file_id:
        raise RuntimeError("DeepSeek 文件上传未返回 file_id")
    body = _post_json(
        f"{root}/chat/completions",
        headers,
        {
            "model": "deepseek-flash",
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "file", "file_id": file_id},
                        {"type": "text", "text": PARSE_PROMPT},
                    ],
                }
            ],
        },
    )
    return _content_text(body)


def _parse_openai(
    provider: ProviderRead,
    config: Settings,
    filename: str,
    mime: str,
    data: bytes,
) -> str:
    root = provider.baseUrl.rstrip("/")
    headers = {"Authorization": f"Bearer {_api_key(provider, config)}"}
    uploaded = _upload_multipart(
        f"{root}/files",
        headers,
        [("purpose", "user_data")],
        filename,
        mime,
        data,
    )
    file_id = str(uploaded.get("id") or "")
    if not file_id:
        raise RuntimeError("OpenAI 文件上传未返回 file_id")
    body = _post_json(
        f"{root}/responses",
        headers,
        {
            "model": provider.model or config.official_model or "gpt-4o-mini",
            "input": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": PARSE_PROMPT},
                        {"type": "input_file", "file_id": file_id},
                    ],
                }
            ],
        },
    )
    return _responses_text(body)


def _parse_anthropic(
    provider: ProviderRead,
    config: Settings,
    filename: str,
    mime: str,
    data: bytes,
) -> str:
    root = provider.baseUrl.rstrip("/")
    headers = {
        "x-api-key": _api_key(provider, config),
        "anthropic-version": "2023-06-01",
        "anthropic-beta": "files-api-2025-04-14",
    }
    uploaded = _upload_multipart(f"{root}/files", headers, [], filename, mime, data)
    file_id = str(uploaded.get("id") or "")
    if not file_id:
        raise RuntimeError("Anthropic 文件上传未返回 file_id")
    body = _post_json(
        f"{root}/messages",
        headers,
        {
            "model": provider.model or config.official_model or "claude-3-5-sonnet-latest",
            "max_tokens": 4096,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "document",
                            "source": {"type": "file", "file_id": file_id},
                        },
                        {"type": "text", "text": PARSE_PROMPT},
                    ],
                }
            ],
        },
    )
    return _anthropic_text(body)


def _parse_gemini(
    provider: ProviderRead,
    config: Settings,
    filename: str,
    mime: str,
    data: bytes,
) -> str:
    root = provider.baseUrl.rstrip("/").removesuffix("/openai")
    model = provider.model or config.official_model or "gemini-2.0-flash"
    encoded = base64.b64encode(data).decode("ascii")
    url = f"{root}/models/{urllib.parse.quote(model)}:generateContent?key={_api_key(provider, config)}"
    body = _post_json(
        url,
        {},
        {
            "contents": [
                {
                    "parts": [
                        {"inline_data": {"mime_type": mime, "data": encoded}},
                        {"text": PARSE_PROMPT},
                    ]
                }
            ]
        },
    )
    candidates = body.get("candidates") or []
    chunks: list[str] = []
    for candidate in candidates:
        for part in ((candidate.get("content") or {}).get("parts") or []):
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                chunks.append(part["text"])
    return "\n".join(chunks).strip()


def _parse_moonshot(
    provider: ProviderRead,
    config: Settings,
    filename: str,
    mime: str,
    data: bytes,
) -> str:
    root = provider.baseUrl.rstrip("/")
    headers = {"Authorization": f"Bearer {_api_key(provider, config)}"}
    uploaded = _upload_multipart(
        f"{root}/files",
        headers,
        [("purpose", "file-extract")],
        filename,
        mime,
        data,
    )
    file_id = str(uploaded.get("id") or "")
    if not file_id:
        raise RuntimeError("Kimi 文件上传未返回 file_id")
    return _parse_json_or_text(_get_bytes(f"{root}/files/{file_id}/content", headers))


def _parse_zhipu(
    provider: ProviderRead,
    config: Settings,
    filename: str,
    mime: str,
    data: bytes,
) -> str:
    root = provider.baseUrl.rstrip("/")
    headers = {"Authorization": f"Bearer {_api_key(provider, config)}"}
    uploaded = _upload_multipart(
        f"{root}/files",
        headers,
        [("purpose", "file-extract")],
        filename,
        mime,
        data,
    )
    file_id = str(uploaded.get("id") or "")
    if not file_id:
        raise RuntimeError("智谱文件上传未返回 file_id")
    parsed = _parse_json_or_text(_get_bytes(f"{root}/files/{file_id}/content", headers))
    try:
        value = json.loads(parsed)
    except ValueError:
        return parsed
    if isinstance(value, dict) and isinstance(value.get("content"), str):
        return value["content"].strip()
    return parsed


def _parse_dashscope(
    provider: ProviderRead,
    config: Settings,
    filename: str,
    mime: str,
    data: bytes,
) -> str:
    root = provider.baseUrl.rstrip("/")
    headers = {"Authorization": f"Bearer {_api_key(provider, config)}"}
    uploaded = _upload_multipart(
        f"{root}/files",
        headers,
        [("purpose", "file-extract")],
        filename,
        mime,
        data,
    )
    file_id = str(uploaded.get("id") or "")
    if not file_id:
        raise RuntimeError("阿里百炼文件上传未返回 file_id")
    configured_model = (provider.model or "").lower()
    model = (
        provider.model
        if "qwen-long" in configured_model or "qwen-doc" in configured_model
        else "qwen-long"
    )
    last_error: Exception | None = None
    for _attempt in range(3):
        try:
            body = _post_json(
                f"{root}/chat/completions",
                headers,
                {
                    "model": model,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": f"fileid://{file_id}"},
                        {"role": "user", "content": PARSE_PROMPT},
                    ],
                },
            )
            text = _content_text(body)
            if text:
                return text
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code == 400:
                time.sleep(1.0)
                continue
            raise
    if last_error is not None:
        raise last_error
    return ""


def _parse_ark(
    provider: ProviderRead,
    config: Settings,
    filename: str,
    mime: str,
    data: bytes,
) -> str:
    root = provider.baseUrl.rstrip("/")
    headers = {"Authorization": f"Bearer {_api_key(provider, config)}"}
    uploaded = _upload_multipart(
        f"{root}/files",
        headers,
        [("purpose", "user_data")],
        filename,
        mime,
        data,
    )
    file_id = str(uploaded.get("id") or "")
    if not file_id:
        raise RuntimeError("火山方舟文件上传未返回 file_id")
    status = str(uploaded.get("status") or "")
    for _attempt in range(15):
        if status in ("", "active", "processed"):
            break
        if status == "failed":
            raise RuntimeError("火山方舟文件解析失败")
        time.sleep(0.8)
        info = _get_json(f"{root}/files/{file_id}", headers)
        status = str(info.get("status") or "")
    body = _post_json(
        f"{root}/responses",
        headers,
        {
            "model": provider.model or config.official_model or "doubao-1-5-pro-32k-250115",
            "input": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_file", "file_id": file_id},
                        {"type": "input_text", "text": PARSE_PROMPT},
                    ],
                }
            ],
        },
    )
    return _responses_text(body)


_ADAPTERS = {
    "deepseek": _parse_deepseek,
    "openai": _parse_openai,
    "anthropic": _parse_anthropic,
    "gemini": _parse_gemini,
    "moonshot": _parse_moonshot,
    "zhipu": _parse_zhipu,
    "dashscope": _parse_dashscope,
    "ark": _parse_ark,
}


def parse_document_with_provider(
    filename: str,
    raw: bytes,
    provider: ProviderRead | object | None,
    config: Settings,
    mode: str = "auto",
    rich_layout: bool = True,
) -> str | None:
    """尝试用厂商原生文件解析接口提取文本；不支持或失败时返回 None。"""
    if not native_document_supported(provider, filename, mode):
        return None
    assert provider is not None
    vendor = detect_vendor(provider)
    adapter = _ADAPTERS.get(vendor or "")
    if adapter is None:
        return None
    mime = mimetypes.guess_type(filename)[0] or "application/pdf"
    try:
        if vendor == "deepseek":
            text = _parse_deepseek(
                provider, config, filename, mime, raw, rich_layout=rich_layout
            )  # type: ignore[arg-type]
        else:
            text = adapter(provider, config, filename, mime, raw)  # type: ignore[arg-type]
    except Exception as exc:  # noqa: BLE001 - 厂商解析失败时记录原因并回退本地解析
        logger.warning(
            "native document parsing failed vendor=%s file=%s: %s", vendor, filename, exc
        )
        return None
    text = (text or "").strip()
    return text[:60000] if text else None


def parse_document_local(filename: str, raw: bytes) -> str:
    """本地解析入口，供回退和测试使用。"""
    return extract_document_text(filename, raw)
