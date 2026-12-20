"""FastAPI 依赖：本地共享令牌鉴权等。"""

from fastapi import Depends, Header, HTTPException, status

from ..config import Settings, get_settings


def verify_api_token(
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    """校验扩展 options 页配置的 X-API-Token。"""
    if x_api_token != settings.api_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="UNAUTHORIZED: X-API-Token 不匹配",
        )
