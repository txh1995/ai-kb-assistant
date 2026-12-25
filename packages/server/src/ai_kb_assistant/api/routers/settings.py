"""设置路由：通用、模型、快捷键与 API 提供方加密读写。"""

from fastapi import APIRouter, Body, Depends
from sqlmodel import Session as DBSession

from ...config import Settings, get_settings, set_api_token
from ...core.settings import (
    add_provider,
    load_settings,
    reset_settings,
    rotate_secret_passphrase,
    save_settings,
)
from ...db.session import get_session
from ...schemas import (
    ApiTokenRead,
    ApiTokenWrite,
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


@router.put("/api-token", response_model=ApiTokenRead)
def update_api_token(
    payload: ApiTokenWrite,
    session: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> ApiTokenRead:
    """在设置页直接修改本地接入令牌，同步写入 .env 并重加密已保存的提供商密钥。"""
    new_token = payload.apiToken
    if new_token != config.api_token:
        rotate_secret_passphrase(session, config.api_token, new_token)
        set_api_token(new_token)
    return ApiTokenRead(ok=True)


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
