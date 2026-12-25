"""模型接口适配：统一端点鉴权与官方接入选择。"""

from collections.abc import Sequence

from ..schemas.settings import ProviderRead


def chat_endpoint(base_url: str, api_key: str) -> tuple[str, dict[str, str], bool]:
    """返回 (请求地址, 请求头, 是否 Anthropic 协议)。"""
    root = base_url.rstrip("/")
    anthropic = "api.anthropic.com" in root
    url = f"{root}/messages" if anthropic else f"{root}/chat/completions"
    headers = (
        {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        if anthropic
        else {"Authorization": f"Bearer {api_key}"}
    )
    return url, headers, anthropic


def resolve_official_provider(
    providers: Sequence[ProviderRead],
    fallback_key: str | None = None,
    prefer_model: str | None = None,
    fallback_base_url: str | None = None,
    fallback_model: str | None = None,
) -> tuple[str, str, str]:
    """挑选官方接入，返回 (base_url, api_key, model)。

    优先使用设置页配置了地址的官方厂商；其次使用环境变量兜底地址与密钥。
    """
    official = [
        item
        for item in providers
        if item.type == "official" and item.baseUrl and (item.apiKey or fallback_key)
    ]
    chosen = next((item for item in official if item.model == prefer_model), None) if prefer_model else None
    if chosen is None:
        chosen = next((item for item in official if item.apiKey), None) or (
            official[0] if official else None
        )
    if chosen is not None:
        api_key = chosen.apiKey or fallback_key
        model = prefer_model or chosen.model or fallback_model
        if api_key and model:
            return chosen.baseUrl, api_key, model

    model = prefer_model or fallback_model
    if fallback_base_url and fallback_key and model:
        return fallback_base_url, fallback_key, model

    raise ValueError("未配置官方模型接入")
