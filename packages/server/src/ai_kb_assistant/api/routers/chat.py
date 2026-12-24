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

OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
DEEPSEEK_MODELS_URL = "https://api.deepseek.com/models"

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


def _fetch_deepseek_models(api_key: str, base_url: str) -> list[ModelRead]:
    url = base_url.rstrip("/") + "/models"
    body = _fetch_json(url, timeout=5, headers={"Authorization": f"Bearer {api_key}"})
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
    """按当前接入提供方返回可用模型清单，并保留设置中已配置的模型。"""
    settings = load_settings(db, config.api_token)
    provider = settings.general.providers[0]

    discovered: list[ModelRead] = []
    try:
        if provider.type == "local":
            discovered = _fetch_ollama_models(provider.baseUrl)
        else:
            api_key = provider.apiKey or config.deepseek_api_key
            if api_key:
                discovered = _fetch_deepseek_models(api_key, provider.baseUrl)
    except (OSError, ValueError):
        discovered = []

    if not discovered:
        discovered = [item.model_copy() for item in FALLBACK_MODELS]

    result: list[ModelRead] = []
    seen: set[str] = set()
    for item in discovered:
        if item.id not in seen:
            seen.add(item.id)
            result.append(item)

    # 把设置里已保存的模型也补齐，避免切换后从下拉中消失
    saved_models = [settings.model.model, *(c.model for c in settings.model.configs)]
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
