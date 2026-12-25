"""账单路由：官方 API 余额与用量摘要（本地模式返回不可用）。"""

import json
import urllib.request
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlmodel import Session as DBSession
from sqlmodel import select

from ...config import Settings, get_settings
from ...core.settings import load_settings
from ...db.models import UsageRecord, utcnow
from ...db.session import get_session
from ...schemas import BillingSummary
from ..deps import verify_api_token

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


@router.get("/summary", response_model=BillingSummary)
def billing_summary(
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> BillingSummary:
    settings = load_settings(db, config.api_token)
    provider = settings.general.providers[0]
    api_key = provider.apiKey or config.official_api_key
    if provider.type != "official" or not api_key:
        return BillingSummary(available=False)

    try:
        balance = _fetch_balance(provider.baseUrl, api_key)
    except (OSError, ValueError, TypeError):
        balance = None
    if balance is None:
        return BillingSummary(available=False)

    records = db.exec(select(UsageRecord).where(UsageRecord.provider == "official")).all()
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
    )
