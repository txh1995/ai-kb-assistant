"""设置路由：通用、模型、快捷键与 API 提供方加密读写。"""

from fastapi import APIRouter, Body, Depends

from ...config import Settings, get_settings
from ...core.settings import add_provider, load_settings, reset_settings, save_settings
from ...db.session import Session as DBSession
from ...db.session import get_session
from ...schemas import (
    ProviderCreate,
    ProviderRead,
    ResetRequest,
    SettingsRead,
    SettingsWrite,
)
from ..deps import verify_api_token

router = APIRouter(
    prefix="/settings",
    tags=["settings"],
    dependencies=[Depends(verify_api_token)],
)


@router.get("", response_model=SettingsRead)
def read_settings(
    session: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> SettingsRead:
    return load_settings(session, config.api_token)


@router.put("", response_model=SettingsRead)
def write_settings(
    payload: SettingsWrite,
    session: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> SettingsRead:
    return save_settings(session, payload, config.api_token)


@router.post("/reset", response_model=SettingsRead)
def reset_settings_route(
    payload: ResetRequest | None = Body(default=None),
    session: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> SettingsRead:
    return reset_settings(session, config.api_token, payload.scope if payload else None)


@router.get("/providers", response_model=list[ProviderRead])
def read_providers(
    session: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> list[ProviderRead]:
    return load_settings(session, config.api_token).general.providers


@router.post("/providers", response_model=list[ProviderRead])
def create_provider(
    payload: ProviderCreate,
    session: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> list[ProviderRead]:
    return add_provider(session, payload, config.api_token)
