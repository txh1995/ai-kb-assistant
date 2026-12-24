"""聊天路由：模型清单与 SSE 流式输出、停止生成（流式部分待实现）。"""

import json
import urllib.request
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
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


def _discover_provider_models(provider, fallback_key: str | None) -> list[ModelRead]:
    """直接请求当前厂商的模型列表接口，只返回厂商已发布/已安装的模型。"""
    try:
        if provider.type == "local":
            found = _fetch_ollama_models(provider.baseUrl)
        else:
            api_key = provider.apiKey or fallback_key
            found = _fetch_official_models(api_key, provider.baseUrl) if api_key else []
    except (OSError, ValueError):
        return []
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
        raise HTTPException(status_code=404, detail="提供商不存在")
    return _discover_provider_models(provider, config.deepseek_api_key)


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
            raise HTTPException(status_code=404, detail="提供商不存在")

    result: list[ModelRead] = []
    seen: set[tuple[str | None, str]] = set()

    def add(item: ModelRead) -> None:
        key = (item.providerId, item.id)
        if item.id and key not in seen:
            seen.add(key)
            result.append(item)

    for provider in target_providers:
        for item in _discover_provider_models(provider, config.deepseek_api_key):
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

    if not result:
        first = target_providers[0] if target_providers else None
        for item in FALLBACK_MODELS:
            add(
                item.model_copy(
                    update={
                        "providerId": first.id if first else None,
                        "providerName": first.name if first else None,
                    }
                )
            )

    return result
