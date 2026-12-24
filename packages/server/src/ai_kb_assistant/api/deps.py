"""FastAPI 依赖：本地共享令牌鉴权等。"""

from fastapi import Depends, Header, status

from ..config import Settings, get_settings
from .errors import api_error


def verify_api_token(
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    """校验扩展 options 页配置的 X-API-Token。"""
    if x_api_token != settings.api_token:
        raise api_error(
            status.HTTP_401_UNAUTHORIZED,
            "UNAUTHORIZED",
            "本地接入令牌不匹配，请在设置页核对后重试",
        )
