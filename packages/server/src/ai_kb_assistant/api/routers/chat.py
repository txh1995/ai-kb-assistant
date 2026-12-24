"""聊天路由：模型清单与 SSE 流式输出、停止生成（流式部分待实现）。"""

import json
import urllib.request

from fastapi import APIRouter, Depends
from sqlmodel import Session as DBSession

from ...config import Settings, get_settings
from ...core.settings import load_settings
from ...db.session import get_session
from ...schemas import ModelRead
from ..deps import verify_api_token

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(verify_api_token)])

FALLBACK_MODELS = [
    ModelRead(id="deepseek-chat", name="DeepSeek Chat", reasoning=False),
    ModelRead(id="deepseek-reasoner", name="DeepSeek Reasoner", reasoning=True),
]

_REASONING_KEYWORDS = ("r1", "reason", "think", "o1", "o3", "o4")


def _is_reasoning(name: str) -> bool:
    lowered = name.lower()
    return any(keyword in lowered for keyword in _REASONING_KEYWORDS)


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


@router.get("/models", response_model=list[ModelRead])
def list_models(
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> list[ModelRead]:
    """聚合全部已配置 API 接入的可用模型，并保留设置中已配置的模型。"""
    settings = load_settings(db, config.api_token)

    discovered: list[ModelRead] = []
    provider_models: list[str] = []
    for provider in settings.general.providers:
        if provider.model:
            provider_models.append(provider.model)
        try:
            if provider.type == "local":
                found = _fetch_ollama_models(provider.baseUrl)
            else:
                api_key = provider.apiKey or config.deepseek_api_key
                found = _fetch_official_models(api_key, provider.baseUrl) if api_key else []
            discovered.extend(found)
        except (OSError, ValueError):
            continue

    if not discovered:
        discovered = [item.model_copy() for item in FALLBACK_MODELS]

    result: list[ModelRead] = []
    seen: set[str] = set()
    for item in discovered:
        if item.id not in seen:
            seen.add(item.id)
            result.append(item)

    # 每个 API 接入的默认模型与已保存的模型配置都要出现在下拉里
    saved_models = [
        *provider_models,
        settings.model.model,
        *(c.model for c in settings.model.configs),
    ]
    for model_id in saved_models:
        if model_id and model_id not in seen:
            seen.add(model_id)
            reasoning = (
                settings.model.reasoningLevel != "标准推理"
                if model_id == settings.model.model
                else _is_reasoning(model_id)
            )
            result.append(ModelRead(id=model_id, name=model_id, reasoning=reasoning))

    return result
