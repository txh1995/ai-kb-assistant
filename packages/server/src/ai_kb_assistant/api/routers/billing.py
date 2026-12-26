"""账单路由：官方 API 余额与用量摘要（本地模式返回不可用）。"""

import json
import urllib.request
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session as DBSession
from sqlmodel import select

from ...config import Settings, get_settings
from ...core.settings import load_settings
from ...db.models import UsageRecord, utcnow
from ...db.session import get_session
from ...schemas import BillingOptions, BillingProviderOption, BillingSummary
from ..deps import verify_api_token
from ..errors import api_error

router = APIRouter(prefix="/billing", tags=["billing"], dependencies=[Depends(verify_api_token)])


def record_usage(
    db: DBSession,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    amount: float = 0.0,
) -> None:
    """供聊天接口在官方 API 调用完成后记录用量，用于账单聚合。"""
    db.add(
        UsageRecord(
            id=str(uuid.uuid4()),
            provider=provider,
            model=model,
            promptTokens=prompt_tokens,
            completionTokens=completion_tokens,
            amount=amount,
            createdAt=utcnow(),
        )
    )
    db.commit()


def _fetch_balance(base_url: str, api_key: str) -> float | None:
    root = base_url.rstrip("/").removesuffix("/v1")
    request = urllib.request.Request(
        f"{root}/user/balance",
        headers={"Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        body = json.loads(response.read().decode("utf-8"))
    infos = body.get("balance_infos") or []
    if not infos:
        return None
    chosen = next((item for item in infos if item.get("currency") == "CNY"), infos[0])
    return float(chosen.get("total_balance", 0))


def _provider_keys(provider: object) -> set[str]:
    """兼容旧数据：用量记录里可能存的是提供商 id、名称或早期固定的 official。"""
    keys = {"official"}
    for attr in ("id", "name"):
        value = getattr(provider, attr, None)
        if value:
            keys.add(str(value))
    return keys


@router.get("/options", response_model=BillingOptions)
def billing_options(
    provider_id: str | None = Query(default=None, alias="providerId"),
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> BillingOptions:
    """返回账单筛选可选的提供商与模型（模型来自已有用量记录）。"""
    settings = load_settings(db, config.api_token)
    providers = settings.general.providers
    if provider_id is not None and not any(item.id == provider_id for item in providers):
        raise api_error(404, "PROVIDER_NOT_FOUND", "指定的模型提供商不存在")
    selected = (
        next((item for item in providers if item.id == provider_id), None)
        if provider_id is not None
        else (providers[0] if providers else None)
    )

    records = db.exec(select(UsageRecord)).all()
    if selected is not None:
        keys = _provider_keys(selected)
        records = [row for row in records if row.provider in keys]
    models = sorted({row.model for row in records if row.model})
    return BillingOptions(
        providers=[
            BillingProviderOption(id=item.id, name=item.name or item.id, type=item.type)
            for item in providers
        ],
        models=models,
    )


@router.get("/summary", response_model=BillingSummary)
def billing_summary(
    provider_id: str | None = Query(default=None, alias="providerId"),
    model: str | None = Query(default=None),
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> BillingSummary:
    settings = load_settings(db, config.api_token)
    providers = settings.general.providers
    if provider_id is not None:
        provider = next((item for item in providers if item.id == provider_id), None)
        if provider is None:
            raise api_error(404, "PROVIDER_NOT_FOUND", "指定的模型提供商不存在")
    else:
        provider = providers[0]
    selected_model = (model or "").strip() or None
    provider_name = provider.name or provider.id

    if provider.type != "official":
        return BillingSummary(
            available=False,
            providerId=provider.id,
            providerName=provider_name,
            model=selected_model,
        )
    api_key = provider.apiKey or config.official_api_key
    if not api_key:
        return BillingSummary(
            available=False,
            providerId=provider.id,
            providerName=provider_name,
            model=selected_model,
        )

    try:
        balance = _fetch_balance(provider.baseUrl, api_key)
    except (OSError, ValueError, TypeError):
        balance = None
    if balance is None:
        return BillingSummary(
            available=False,
            providerId=provider.id,
            providerName=provider_name,
            model=selected_model,
        )

    keys = _provider_keys(provider)
    records = [
        row
        for row in db.exec(select(UsageRecord)).all()
        if row.provider in keys and (selected_model is None or row.model == selected_model)
    ]
    now = datetime.now(timezone.utc)
    today_prefix = now.date().isoformat()
    month_prefix = today_prefix[:7]

    today_tokens = 0
    month_tokens = 0
    today_amount = 0.0
    month_amount = 0.0
    for row in records:
        tokens = row.promptTokens + row.completionTokens
        if row.createdAt.startswith(month_prefix):
            month_tokens += tokens
            month_amount += row.amount
        if row.createdAt.startswith(today_prefix):
            today_tokens += tokens
            today_amount += row.amount

    return BillingSummary(
        balance=balance,
        monthTokens=month_tokens,
        todayTokens=today_tokens,
        todayAmount=round(today_amount, 2),
        monthAmount=round(month_amount, 2),
        available=True,
        providerId=provider.id,
        providerName=provider_name,
        model=selected_model,
    )
