"""聊天路由：模型清单、SSE 流式对话与停止生成。"""

import base64
import json
import re
import threading
import urllib.error
import urllib.request
import uuid
from typing import Annotated, Any, Iterator

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlmodel import Session as DBSession
from sqlmodel import col, select
from starlette.background import BackgroundTask

from ...config import Settings, get_settings
from ...core.document_parsing import native_document_supported, parse_document_with_provider
from ...core.documents import extract_document_text
from ...core.llm import chat_endpoint
from ...core.ocr import extract_text
from ...core.search import format_search_results, search_web
from ...core.settings import load_settings
from ...db.models import Message, SessionModel, utcnow
from ...db.session import engine, get_session
from ...schemas import ChatRequest, ModelRead, StopRequest
from ..deps import verify_api_token
from ..errors import api_error
from .billing import record_usage

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(verify_api_token)])

_REASONING_KEYWORDS = ("r1", "reason", "think", "o1", "o3", "o4")


def _is_reasoning(name: str) -> bool:
    lowered = name.lower()
    return any(keyword in lowered for keyword in _REASONING_KEYWORDS)


def _reasoning_enabled(level: str | None) -> bool:
    return bool(level) and level not in ("关闭", "标准推理")


def _fetch_json(url: str, timeout: int, headers: dict[str, str] | None = None) -> dict:
    request = urllib.request.Request(
        url,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _fetch_ollama_models(base_url: str) -> list[ModelRead]:
    tags_url = base_url.rstrip("/").removesuffix("/v1") + "/api/tags"
    body = _fetch_json(tags_url, timeout=3)
    result: list[ModelRead] = []
    for item in body.get("models", []):
        model_id = str(item.get("name") or item.get("model") or "").strip()
        if model_id:
            result.append(
                ModelRead(id=model_id, name=model_id, reasoning=_is_reasoning(model_id))
            )
    return result


def _fetch_official_models(api_key: str, base_url: str) -> list[ModelRead]:
    url = base_url.rstrip("/") + "/models"
    headers = (
        {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        if "api.anthropic.com" in base_url
        else {"Authorization": f"Bearer {api_key}"}
    )
    body = _fetch_json(url, timeout=5, headers=headers)
    result: list[ModelRead] = []
    for item in body.get("data", []):
        model_id = str(item.get("id") or "").strip()
        if model_id:
            result.append(
                ModelRead(id=model_id, name=model_id, reasoning=_is_reasoning(model_id))
            )
    return result


def _discover_provider_models(
    provider,
    fallback_key: str | None,
    *,
    strict: bool = False,
) -> list[ModelRead]:
    """直接请求当前厂商的模型列表接口，只返回厂商已发布/已安装的模型。"""
    if not provider.baseUrl.strip():
        if strict:
            raise api_error(502, "MODEL_LIST_UNAVAILABLE", "请先配置该厂商的 API 地址")
        return []
    found: list[ModelRead] = []
    try:
        if provider.type == "local":
            found = _fetch_ollama_models(provider.baseUrl)
        else:
            api_key = provider.apiKey or fallback_key
            if not api_key:
                if strict:
                    raise api_error(
                        502,
                        "MODEL_LIST_UNAVAILABLE",
                        "请先填写该厂商的 API Key 并保存，再查询模型列表",
                    )
                return []
            found = _fetch_official_models(api_key, provider.baseUrl)
    except urllib.error.HTTPError as exc:
        if strict:
            reason = (
                "API Key 无效或已过期，请在「API 接入」中重新填写并保存"
                if exc.code in (401, 403)
                else f"厂商接口返回 HTTP {exc.code}，请检查 API 地址与密钥"
            )
            raise api_error(502, "MODEL_LIST_UNAVAILABLE", reason) from exc
    except (OSError, ValueError) as exc:
        if strict:
            raise api_error(
                502,
                "MODEL_LIST_UNAVAILABLE",
                "无法连接厂商模型列表接口，请检查网络或 API 地址",
            ) from exc
    return [
        item.model_copy(
            update={"providerId": provider.id, "providerName": provider.name}
        )
        for item in found
    ]


@router.get("/providers/{provider_id}/models", response_model=list[ModelRead])
def provider_models(
    provider_id: str,
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> list[ModelRead]:
    """直接查询指定提供商当前发布的模型选项，不混入默认模型或自定义模型。"""
    settings = load_settings(db, config.api_token)
    provider = next((item for item in settings.general.providers if item.id == provider_id), None)
    if provider is None:
        raise api_error(404, "PROVIDER_NOT_FOUND", "指定的模型提供商不存在")
    return _discover_provider_models(provider, config.official_api_key, strict=True)


@router.get("/models", response_model=list[ModelRead])
def list_models(
    provider_id: Annotated[str | None, Query(alias="providerId")] = None,
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> list[ModelRead]:
    """返回已配置 API 接入的可用模型，可按 providerId 只查询单个提供商。"""
    settings = load_settings(db, config.api_token)
    providers = settings.general.providers

    target_providers = providers
    if provider_id is not None:
        target_providers = [item for item in providers if item.id == provider_id]
        if not target_providers:
            raise api_error(404, "PROVIDER_NOT_FOUND", "指定的模型提供商不存在")

    result: list[ModelRead] = []
    seen: set[tuple[str | None, str]] = set()

    def add(item: ModelRead) -> None:
        key = (item.providerId, item.id)
        if item.id and key not in seen:
            seen.add(key)
            result.append(item)

    for provider in target_providers:
        for item in _discover_provider_models(provider, config.official_api_key):
            add(item)

        # 远端不可用时仍要保留该接入配置的默认模型
        if provider.model:
            add(
                ModelRead(
                    id=provider.model,
                    name=provider.model,
                    reasoning=_is_reasoning(provider.model),
                    providerId=provider.id,
                    providerName=provider.name,
                )
            )

        for custom_model in settings.model.customModels.get(provider.id, []):
            level = next(
                (
                    item.reasoningLevel
                    for item in settings.model.configs
                    if item.providerId == provider.id and item.model == custom_model
                ),
                "",
            )
            add(
                ModelRead(
                    id=custom_model,
                    name=custom_model,
                    reasoning=_reasoning_enabled(level),
                    providerId=provider.id,
                    providerName=provider.name,
                )
            )

    # 已保存的模型配置按自身 providerId 归属；旧数据按默认模型匹配提供商
    for model_config in settings.model.configs:
        matched = next(
            (item for item in providers if item.id == model_config.providerId),
            None,
        ) or next(
            (item for item in providers if item.model == model_config.model),
            providers[0] if providers else None,
        )
        if provider_id is not None and (matched is None or matched.id != provider_id):
            continue
        add(
            ModelRead(
                id=model_config.model,
                name=model_config.model,
                reasoning=_reasoning_enabled(model_config.reasoningLevel),
                providerId=matched.id if matched else None,
                providerName=matched.name if matched else None,
            )
        )

    return result


_stopped_sessions: set[str] = set()
_stop_lock = threading.Lock()


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _iter_upstream(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    anthropic: bool = False,
) -> Iterator[tuple[str, str, dict[str, Any] | None]]:
    """解析上游 SSE 流，产出 (正文增量, 思考增量, 用量)。"""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        for raw in response:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":") or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                body = json.loads(data)
            except ValueError:
                continue
            if body.get("type") == "message_start":
                usage = (body.get("message") or {}).get("usage")
                if usage:
                    yield "", "", usage
                continue
            if anthropic:
                delta = body.get("delta") or {}
                if body.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                    yield str(delta.get("text", "")), "", None
                elif (
                    body.get("type") == "content_block_delta"
                    and delta.get("type") == "thinking_delta"
                ):
                    yield "", str(delta.get("thinking", "")), None
                elif body.get("type") == "message_delta":
                    yield "", "", body.get("usage")
                continue
            choices = body.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                text = delta.get("content") or ""
                reasoning = delta.get("reasoning_content") or ""
                if text or reasoning:
                    yield str(text), str(reasoning), body.get("usage")
            elif body.get("usage"):
                yield "", "", body.get("usage")


def _format_attachments(
    payload: ChatRequest,
    providers: list | None = None,
    config: Settings | None = None,
    provider: object | None = None,
    parsing_mode: str = "auto",
    rich_layout: bool = True,
) -> str:
    """把上传的文本/图片附件转成模型可读文本：文档支持厂商原生解析并自动回退本地解析。"""
    if not payload.attachments:
        return ""
    sections: list[str] = []
    for item in payload.attachments:
        name = (item.name or "未命名文件").strip()
        if item.kind == "image":
            recognized = ""
            if item.content:
                try:
                    recognized = extract_text(item.content).strip()
                except Exception:  # noqa: BLE001 - OCR 不可用时继续尝试视觉识别
                    recognized = ""
                if not recognized:
                    try:
                        from .tools import VISION_RECOGNIZE_SYSTEM, _vision_completion

                        recognized = _vision_completion(
                            item.content,
                            VISION_RECOGNIZE_SYSTEM,
                            "请详细识别这张图片的内容，包括主体、场景、可见文字、风格、色彩和构图。",
                            "图片识别",
                            providers or [],
                            config,
                        ).strip()
                    except Exception:  # noqa: BLE001 - 视觉模型也不可用时保留占位说明
                        recognized = ""
            body = recognized or "（图片内容未能识别出文字）"
        elif item.kind == "file":
            body = ""
            raw = b""
            native_attempted = False
            if item.content:
                try:
                    encoded = item.content.split(",", 1)[1] if "," in item.content else item.content
                    raw = base64.b64decode(encoded)
                    if parsing_mode != "local" and provider is not None and config is not None:
                        native_attempted = native_document_supported(provider, name, parsing_mode)
                        native = parse_document_with_provider(
                            name,
                            raw,
                            provider,
                            config,
                            parsing_mode,
                            rich_layout=rich_layout,
                        )
                        if native:
                            body = native
                except Exception as exc:  # noqa: BLE001 - 解析失败时给出原因让模型知晓
                    body = f"（文件解析失败：{exc}）"
            if not body and raw:
                try:
                    local_text = extract_document_text(name, raw)
                    body = (
                        f"（云端解析不可用，已回退本地解析）\n{local_text}"
                        if native_attempted
                        else local_text
                    )
                except Exception as exc:  # noqa: BLE001 - 本地解析失败时给出原因让模型知晓
                    body = f"（本地文件解析失败：{exc}）"
            body = body or "（未能从该文件中提取到文字内容）"
        else:
            body = (item.content or "").strip() or "（文件内容为空或不支持读取）"
        sections.append(f"【附件：{name}】\n{body[:60000]}")
    return "\n\n".join(sections)


def _reasoning_level_active(level: str | None) -> bool:
    return bool(level) and level not in ("关闭", "标准推理")


def _trim_history(
    messages: list[dict[str, str]],
    context_size: int | None,
) -> list[dict[str, str]]:
    """按上下文大小设置裁剪历史消息，优先保留最近对话。"""
    if not context_size or context_size <= 0:
        return messages
    # 粗略按 1 token ≈ 2 字符估算预算，避免超出模型上下文窗口
    budget_chars = max(2048, int(context_size * 2))
    kept: list[dict[str, str]] = []
    used = 0
    for item in reversed(messages):
        size = len(str(item.get("content") or ""))
        if kept and used + size > budget_chars:
            break
        kept.append(item)
        used += size
    kept.reverse()
    return kept


def _apply_deep_thinking(
    upstream: dict[str, Any],
    base_url: str,
    provider_type: str,
    model: str,
    anthropic: bool,
    enabled: bool,
    level: str = "",
) -> None:
    """按厂商/模型能力与推理档位附加推理参数；不支持的模型仍通过系统提示引导深入思考。"""
    lowered_model = model.lower()
    lowered_base = base_url.lower()
    depth_map = {"低": "low", "中": "high", "高": "high", "最高": "max"}
    effort_map = {"低": "low", "中": "medium", "高": "high", "最高": "high"}
    budget_map = {"低": 1024, "中": 2048, "高": 4096, "最高": 8192}
    if not enabled:
        # DeepSeek V4 默认开启思考模式，关闭时显式传入 disabled
        if "api.deepseek.com" in lowered_base or "deepseek" in lowered_base:
            upstream["thinking"] = {"type": "disabled"}
        return
    effort = effort_map.get(level, "medium")
    budget = budget_map.get(level, 2048)
    if anthropic:
        if re.search(r"claude-(?:3[.-]7|4|sonnet-4|opus-4)", lowered_model):
            upstream["max_tokens"] = max(int(upstream.get("max_tokens") or 4096), budget + 4096)
            upstream["thinking"] = {"type": "enabled", "budget_tokens": budget}
        return
    if provider_type == "local" or "11434" in lowered_base or "ollama" in lowered_base:
        if re.search(r"r1|reason|think|qwen3|qwq|deepseek-v3", lowered_model):
            upstream["think"] = True
        return
    if "openrouter" in lowered_base:
        upstream["reasoning"] = {"effort": effort}
        return
    if "api.openai.com" in lowered_base:
        if re.search(r"(?:^|[/_-])(?:o1|o3|o4|gpt-5)", lowered_model):
            upstream["reasoning_effort"] = effort
        return
    if "api.x.ai" in lowered_base:
        if re.search(r"grok-(?:3|4)", lowered_model):
            upstream["reasoning_effort"] = "low" if level == "低" else "high"
        return
    if "dashscope" in lowered_base or "aliyuncs.com" in lowered_base:
        if "qwen3" in lowered_model or "thinking" in lowered_model:
            upstream["enable_thinking"] = True
        return
    if "moonshot" in lowered_base:
        if "kimi-k2" in lowered_model or "thinking" in lowered_model:
            upstream["thinking"] = {"type": "enabled"}
        return
    if "bigmodel.cn" in lowered_base:
        if re.search(r"glm-(?:4\.5|4\.6|5|z1)|thinking", lowered_model):
            upstream["thinking"] = {"type": "enabled"}
        return
    if "hunyuan.cloud.tencent.com" in lowered_base:
        if re.search(r"t1|thinking|reason", lowered_model):
            upstream["enable_thinking"] = True
        return
    if "api.mistral.ai" in lowered_base:
        if "magistral" in lowered_model or "reason" in lowered_model:
            upstream["reasoning_effort"] = effort
        return
    if "deepseek.com" in lowered_base:
        upstream["thinking"] = {"type": "enabled"}
        upstream["reasoning_effort"] = depth_map.get(level, "high")
        return
    # 混元 / MiniMax 等厂商：推理模型本身会输出思考过程，普通模型依靠系统提示，
    # 如需为其它厂商附加自定义推理参数，可通过 REASONING_EXTRA_PARAMS 配置 JSON


def _is_deepseek_provider(base_url: str, name: str = "") -> bool:
    lowered = base_url.lower()
    return "api.deepseek.com" in lowered or "deepseek" in lowered or "deepseek" in name.lower()


def _generate_session_title(
    url: str,
    headers: dict[str, str],
    anthropic: bool,
    model: str,
    base_url: str,
    question: str,
    answer: str,
) -> str:
    """用当前模型生成简短会话标题；失败时返回空字符串由调用方忽略。"""
    prompt = (
        "请根据以下对话生成一个不超过 12 个汉字的中文标题，只输出标题文本，"
        "不要加引号、标点或解释。\n"
        f"用户：{question[:400]}\n助手：{answer[:400]}"
    )
    if anthropic:
        payload = {
            "model": model,
            "max_tokens": 64,
            "messages": [{"role": "user", "content": prompt}],
        }
    else:
        payload = {
            "model": model,
            "stream": False,
            "messages": [{"role": "user", "content": prompt}],
        }
        if re.search(r"(?:^|[/_-])(?:o1|o3|o4|gpt-5)", model.lower()):
            payload["max_completion_tokens"] = 64
        else:
            payload["max_tokens"] = 64
        if _is_deepseek_provider(base_url):
            payload["thinking"] = {"type": "disabled"}
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        body = json.loads(response.read().decode("utf-8"))
    if anthropic:
        blocks = body.get("content")
        text = "".join(
            str(block.get("text", ""))
            for block in blocks or []
            if isinstance(block, dict) and block.get("type") == "text"
        )
    else:
        choices = body.get("choices") or []
        message = (choices[0].get("message") or {}) if choices else {}
        text = str(message.get("content") or "")
    title = re.sub(r"\s+", " ", text).strip().strip("\"'“”‘’《》[]【】")
    title = title.rstrip("。.!！?？")
    return title[:30]


def _generate_title_background(
    url: str,
    headers: dict[str, str],
    anthropic: bool,
    model: str,
    base_url: str,
    question: str,
    holder: dict[str, str],
    session_id: str,
    db_engine: object,
) -> None:
    """流式响应结束后异步生成会话标题，不阻塞对话完成。"""
    answer = (holder.get("content") or "").strip()
    if not answer:
        return
    try:
        title = _generate_session_title(url, headers, anthropic, model, base_url, question, answer)
    except Exception:  # noqa: BLE001 - 标题生成失败不影响对话结果
        return
    if not title:
        return
    try:
        with DBSession(db_engine) as title_db:  # type: ignore[arg-type]
            row = title_db.get(SessionModel, session_id)
            if row:
                row.title = title
                title_db.add(row)
                title_db.commit()
    except Exception:  # noqa: BLE001 - 数据库写入失败忽略
        return


def _reasoning_extra_keys(config: Settings) -> set[str]:
    raw = (config.reasoning_extra_params or "").strip()
    if not raw:
        return set()
    try:
        extra = json.loads(raw)
    except ValueError:
        return set()
    return {str(key) for key in extra} if isinstance(extra, dict) else set()


def _format_http_error(exc: urllib.error.HTTPError) -> str:
    """读取厂商错误响应体中的错误信息，便于定位参数兼容性问题。"""
    detail = ""
    try:
        raw = exc.read().decode("utf-8", errors="replace").strip()
    except Exception:  # noqa: BLE001
        raw = ""
    if raw:
        try:
            body = json.loads(raw)
            error_obj = body.get("error") if isinstance(body, dict) else None
            if isinstance(error_obj, dict):
                detail = str(error_obj.get("message") or error_obj.get("code") or "").strip()
            elif isinstance(body, dict):
                detail = str(body.get("message") or body.get("detail") or "").strip()
            if not detail:
                detail = raw[:200]
        except ValueError:
            detail = raw[:200]
    return f"{exc}：{detail}" if detail else str(exc)


def _strip_reasoning_params(payload: dict[str, Any], extra_keys: set[str]) -> dict[str, Any]:
    """构造去掉厂商推理参数的降级请求，用于不支持参数的模型重试。"""
    keys = {
        "thinking",
        "reasoning_effort",
        "reasoning",
        "enable_thinking",
        "think",
        "reasoning_split",
        "extra_body",
        *extra_keys,
    }
    return {key: value for key, value in payload.items() if key not in keys}


def _apply_max_output(
    upstream: dict[str, Any],
    model: str,
    anthropic: bool,
    max_tokens: int | None,
) -> None:
    """按配置限制最大输出 token；OpenAI 推理系列使用 max_completion_tokens。"""
    if not max_tokens or max_tokens <= 0:
        return
    if anthropic:
        upstream["max_tokens"] = int(max_tokens)
        return
    if re.search(r"(?:^|[/_-])(?:o1|o3|o4|gpt-5)", model.lower()):
        upstream["max_completion_tokens"] = int(max_tokens)
    else:
        upstream["max_tokens"] = int(max_tokens)


def _apply_reasoning_extra(upstream: dict[str, Any], config: Settings) -> None:
    """合并 REASONING_EXTRA_PARAMS，适配任意厂商的自定义推理参数。"""
    raw = (config.reasoning_extra_params or "").strip()
    if not raw:
        return
    try:
        extra = json.loads(raw)
    except ValueError:
        return
    if not isinstance(extra, dict):
        return
    for key, value in extra.items():
        upstream[str(key)] = value


def _estimate_amount(config: Settings, prompt: int, completion: int) -> float:
    input_price = float(config.token_price_input or 0)
    output_price = float(config.token_price_output or 0)
    if input_price <= 0 and output_price <= 0:
        return 0.0
    return round(
        prompt / 1_000_000 * input_price + completion / 1_000_000 * output_price,
        6,
    )


_STREAM_USAGE_HOSTS = (
    "api.openai.com",
    "api.deepseek.com",
    "dashscope.aliyuncs.com",
    "api.moonshot.cn",
    "openrouter.ai",
    "api.x.ai",
    "open.bigmodel.cn",
    "ark.cn-beijing.volces.com",
    "api.minimax.cn",
    "api.hunyuan.cloud.tencent.com",
    "api.mistral.ai",
)


def _iter_responses_upstream(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
) -> Iterator[tuple[str, str, dict[str, Any] | None]]:
    """解析 OpenAI Responses API 的 SSE 事件流，产出正文、思考、用量。"""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        for raw in response:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":") or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                event = json.loads(data)
            except ValueError:
                continue
            event_type = str(event.get("type") or "")
            if event_type in ("response.output_text.delta", "response.text.delta"):
                yield str(event.get("delta") or ""), "", None
            elif event_type in (
                "response.reasoning_summary_text.delta",
                "response.reasoning_text.delta",
            ):
                yield "", str(event.get("delta") or ""), None
            elif event_type == "response.completed":
                response_body = event.get("response") or {}
                usage = response_body.get("usage") or event.get("usage")
                if usage:
                    yield "", "", usage
            elif event_type in ("response.failed", "error"):
                error_body = (event.get("response") or {}).get("error") or event.get("error") or {}
                message = error_body.get("message") if isinstance(error_body, dict) else str(error_body)
                raise RuntimeError(str(message or "模型调用失败"))


@router.post("/completions")
def chat_completions(
    payload: ChatRequest,
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> StreamingResponse:
    """流式对话：保存用户与助手消息，按 SSE 协议输出 delta / reasoning / error / done。"""
    settings = load_settings(db, config.api_token)
    providers = settings.general.providers
    session_row = db.get(SessionModel, payload.session_id) if payload.session_id else None
    if session_row is None:
        session_row = SessionModel(
            id=payload.session_id or str(uuid.uuid4()),
            title=payload.content[:40],
            model=payload.model or settings.model.model,
        )
        db.add(session_row)
        db.commit()
        db.refresh(session_row)

    if session_row.title in ("新会话", ""):
        session_row.title = payload.content[:40]
    if not session_row.summary:
        session_row.summary = payload.content[:120]

    chosen = (
        next((p for p in providers if p.model == payload.model), None) if payload.model else None
    )
    if chosen is None:
        chosen = next((p for p in providers if p.type == payload.provider), None) or providers[0]
    model = payload.model or chosen.model or settings.model.model
    session_row.model = model
    session_row.updated_at = utcnow()
    db.add(session_row)
    db.commit()
    existing_message = db.exec(
        select(Message).where(Message.session_id == session_row.id).limit(1)
    ).first()
    should_generate_title = existing_message is None and bool(payload.content.strip())

    attachment_text = _format_attachments(
        payload,
        providers,
        config,
        chosen,
        settings.general.documentParsingMode,
        rich_layout=settings.general.documentRichLayout,
    )
    user_content = (
        f"{payload.content}\n\n{attachment_text}" if attachment_text else payload.content
    )
    user_id = str(uuid.uuid4())
    assistant_id = str(uuid.uuid4())
    session_id = session_row.id
    db.add(
        Message(
            id=user_id,
            session_id=session_id,
            role="user",
            content=user_content,
            status="done",
        )
    )
    db.add(
        Message(
            id=assistant_id,
            session_id=session_id,
            role="assistant",
            content="",
            reasoning="",
            status="streaming",
        )
    )
    db.commit()

    history = db.exec(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(col(Message.created_at).asc())
    ).all()
    reasoning_active = bool(payload.deep_thinking) or _reasoning_level_active(
        payload.reasoning_level
    )
    system_parts = ["请进行深入思考后作答。"] if reasoning_active else []
    search_context = ""
    lowered_chosen_base = chosen.baseUrl.lower()
    deepseek_search = bool(payload.web_search) and _is_deepseek_provider(
        chosen.baseUrl, chosen.name
    )
    openai_search = bool(payload.web_search) and "api.openai.com" in lowered_chosen_base
    anthropic_search = bool(payload.web_search) and (
        "api.anthropic.com" in lowered_chosen_base
        and "claude" in model.lower()
        and bool(re.search(r"claude-(?:3[.-]7|4|sonnet|opus)", model.lower()))
    )
    dashscope_search = bool(payload.web_search) and (
        "dashscope" in lowered_chosen_base or "aliyuncs.com" in lowered_chosen_base
    )
    openrouter_search = bool(payload.web_search) and "openrouter.ai" in lowered_chosen_base
    zhipu_search = bool(payload.web_search) and "bigmodel.cn" in lowered_chosen_base
    server_web_search = (
        deepseek_search
        or openai_search
        or anthropic_search
        or dashscope_search
        or openrouter_search
        or zhipu_search
    )
    if server_web_search:
        system_parts.append(
            "你已具备服务端联网搜索能力，需要实时信息时请使用联网搜索并在回答中标注参考来源。"
        )
    elif payload.web_search:
        try:
            results = search_web(
                payload.content,
                limit=5,
                provider=config.search_provider,
                api_key=config.search_api_key,
            )
        except Exception:  # noqa: BLE001 - 搜索异常时不影响正常对话
            results = []
        if results:
            search_context = "\n\n" + format_search_results(payload.content, results)
            system_parts.append(
                "已附带实时联网搜索结果，请优先依据搜索结果回答，并在引用信息后标注来源链接。"
            )
        else:
            system_parts.append(
                "联网搜索未返回可用结果，请明确告知用户当前无法联网检索，并基于已有知识谨慎回答。"
            )
    messages: list[dict[str, str]] = []
    for item in history:
        if item.id in (user_id, assistant_id) or not item.content or item.status == "error":
            continue
        if item.role == "system":
            system_parts.append(item.content)
        else:
            messages.append(
                {
                    "role": item.role if item.role in ("user", "assistant") else "user",
                    "content": item.content,
                }
            )
    messages = _trim_history(messages, payload.context_size)
    messages.append({"role": "user", "content": user_content + search_context})

    base_url = chosen.baseUrl.rstrip("/")
    api_key = chosen.apiKey or (config.official_api_key if chosen.type == "official" else "ollama")
    chat_url, headers, anthropic = chat_endpoint(base_url, api_key)
    url = chat_url
    responses_mode = openai_search and not anthropic
    if anthropic:
        upstream: dict[str, Any] = {
            "model": model,
            "max_tokens": 4096,
            "stream": True,
            "messages": messages,
        }
        if system_parts:
            upstream["system"] = "\n".join(system_parts)
        if anthropic_search:
            upstream["tools"] = [
                {"type": "web_search_20250305", "name": "web_search", "max_uses": 5}
            ]
    elif responses_mode:
        url = f"{base_url}/responses"
        input_items: list[dict[str, Any]] = []
        if system_parts:
            input_items.append({"role": "system", "content": "\n".join(system_parts)})
        input_items.extend(messages)
        upstream = {
            "model": model,
            "stream": True,
            "input": input_items,
            "tools": [{"type": "web_search"}],
        }
    else:
        upstream = {
            "model": model,
            "stream": True,
            "messages": (
                [{"role": "system", "content": "\n".join(system_parts)}] if system_parts else []
            )
            + messages,
        }
        if chosen.type == "official" and any(host in base_url.lower() for host in _STREAM_USAGE_HOSTS):
            upstream["stream_options"] = {"include_usage": True}
        if dashscope_search:
            upstream["enable_search"] = True
    _apply_max_output(upstream, model, anthropic, config.max_output_tokens)
    _apply_deep_thinking(
        upstream,
        base_url,
        chosen.type,
        model,
        anthropic,
        reasoning_active,
        payload.reasoning_level or "",
    )
    if reasoning_active:
        _apply_reasoning_extra(upstream, config)
    if deepseek_search:
        existing_tools = list(upstream.get("tools") or [])
        existing_tools.extend(
            [
                {"type": "deepseek_web_search"},
                {"type": "deepseek_read_url"},
            ]
        )
        upstream["tools"] = existing_tools
    if zhipu_search:
        existing_tools = list(upstream.get("tools") or [])
        existing_tools.append(
            {
                "type": "web_search",
                "web_search": {"enable": True, "search_result": True},
            }
        )
        upstream["tools"] = existing_tools
    if openrouter_search:
        plugins = list(upstream.get("plugins") or [])
        plugins.append({"id": "web"})
        upstream["plugins"] = plugins
    if responses_mode:
        if "reasoning_effort" in upstream:
            upstream["reasoning"] = {"effort": upstream.pop("reasoning_effort")}
        if "max_completion_tokens" in upstream:
            upstream["max_output_tokens"] = upstream.pop("max_completion_tokens")
        if "max_tokens" in upstream:
            upstream["max_output_tokens"] = upstream.pop("max_tokens")
        upstream.pop("stream_options", None)
    provider_id = chosen.id
    provider_type = chosen.type
    title_holder: dict[str, str] = {"content": ""}
    title_task = (
        BackgroundTask(
            _generate_title_background,
            chat_url,
            headers,
            anthropic,
            model,
            base_url,
            payload.content,
            title_holder,
            session_id,
            engine,
        )
        if should_generate_title and chosen.type == "official"
        else None
    )

    def event_stream() -> Iterator[str]:
        content = ""
        reasoning = ""
        usage: dict[str, Any] | None = None
        result_status = "done"
        error_message = ""
        try:
            if not base_url or (provider_type == "official" and not api_key):
                raise RuntimeError("未配置该提供方的 API 地址或 API Key")
            attempts: list[dict[str, Any]] = [
                {"url": url, "payload": upstream, "responses": responses_mode}
            ]
            if reasoning_active:
                stripped = _strip_reasoning_params(upstream, _reasoning_extra_keys(config))
                if stripped != upstream:
                    attempts.append({"url": url, "payload": stripped, "responses": responses_mode})

            def build_local_search_attempt() -> dict[str, Any]:
                results: list[Any] = []
                try:
                    results = search_web(
                        payload.content,
                        limit=5,
                        provider=config.search_provider,
                        api_key=config.search_api_key,
                    )
                except Exception:  # noqa: BLE001 - 本地搜索失败时仍然继续对话
                    results = []
                if results:
                    local_context = "\n\n" + format_search_results(payload.content, results)
                    instruction = (
                        "已附带实时联网搜索结果，请优先依据搜索结果回答，并在引用信息后标注来源链接。"
                    )
                else:
                    local_context = ""
                    instruction = (
                        "联网搜索未返回可用结果，请明确告知用户当前无法联网检索，并基于已有知识谨慎回答。"
                    )
                local_system = [
                    part for part in system_parts if "服务端联网搜索能力" not in part
                ] + [instruction]
                local_messages = messages[:-1] + [
                    {"role": "user", "content": user_content + local_context}
                ]
                if anthropic:
                    local_payload: dict[str, Any] = {
                        "model": model,
                        "max_tokens": 4096,
                        "stream": True,
                        "messages": local_messages,
                        "system": "\n".join(local_system),
                    }
                else:
                    local_payload = {
                        "model": model,
                        "stream": True,
                        "messages": (
                            [{"role": "system", "content": "\n".join(local_system)}]
                            if local_system
                            else []
                        )
                        + local_messages,
                    }
                    if chosen.type == "official" and any(
                        host in base_url.lower() for host in _STREAM_USAGE_HOSTS
                    ):
                        local_payload["stream_options"] = {"include_usage": True}
                _apply_max_output(local_payload, model, anthropic, config.max_output_tokens)
                _apply_deep_thinking(
                    local_payload,
                    base_url,
                    chosen.type,
                    model,
                    anthropic,
                    reasoning_active,
                    payload.reasoning_level or "",
                )
                if reasoning_active:
                    _apply_reasoning_extra(local_payload, config)
                    stripped_local = _strip_reasoning_params(
                        local_payload, _reasoning_extra_keys(config)
                    )
                    if stripped_local != local_payload:
                        local_payload = stripped_local
                return {"url": chat_url, "payload": local_payload, "responses": False}

            local_search_added = False
            attempt_index = 0
            while attempt_index < len(attempts):
                attempt = attempts[attempt_index]
                started = False
                try:
                    stream_events = (
                        _iter_responses_upstream(
                            str(attempt["url"]), headers, attempt["payload"]
                        )
                        if attempt["responses"]
                        else _iter_upstream(
                            str(attempt["url"]), headers, attempt["payload"], anthropic
                        )
                    )
                    for text, thought, chunk_usage in stream_events:
                        started = True
                        with _stop_lock:
                            stopped = session_id in _stopped_sessions
                        if stopped:
                            with _stop_lock:
                                _stopped_sessions.discard(session_id)
                            result_status = "stopped"
                            break
                        if text:
                            content += text
                            yield _sse({"type": "delta", "text": text})
                        if thought:
                            reasoning += thought
                            yield _sse({"type": "reasoning", "text": thought})
                        if chunk_usage:
                            usage = {
                                **(usage or {}),
                                **{
                                    key: value
                                    for key, value in chunk_usage.items()
                                    if value is not None
                                },
                            }
                    break
                except urllib.error.HTTPError as exc:
                    if not started and exc.code in (400, 422):
                        if attempt_index < len(attempts) - 1:
                            attempt_index += 1
                            continue
                        if server_web_search and not local_search_added:
                            local_search_added = True
                            attempts.append(build_local_search_attempt())
                            attempt_index += 1
                            continue
                    raise
        except (urllib.error.URLError, OSError, ValueError, RuntimeError) as exc:
            result_status = "error"
            error_message = (
                _format_http_error(exc)
                if isinstance(exc, urllib.error.HTTPError)
                else str(exc)
            )
            yield _sse({"type": "error", "code": "MODEL_UNAVAILABLE", "message": error_message})

        with DBSession(engine) as stream_db:
            row = stream_db.get(Message, assistant_id)
            if row:
                row.content = content or (
                    f"生成失败：{error_message}" if result_status == "error" else ""
                )
                row.reasoning = reasoning or None
                row.status = result_status
                stream_db.add(row)
            session_update = stream_db.get(SessionModel, session_id)
            if session_update:
                session_update.updated_at = utcnow()
                stream_db.add(session_update)
            stream_db.commit()
            if provider_type == "official" and usage:
                prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
                completion = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
                record_usage(
                    stream_db,
                    provider_id,
                    model,
                    prompt,
                    completion,
                    amount=_estimate_amount(config, prompt, completion),
                )
        title_holder["content"] = content
        yield _sse({"type": "done", "usage": usage})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        background=title_task,
    )


@router.post("/stop")
def stop_chat(payload: StopRequest) -> dict[str, bool]:
    with _stop_lock:
        _stopped_sessions.add(payload.session_id)
    return {"stopped": True}
