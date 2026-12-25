"""本地后端配置加载。"""

import os
import re
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = SERVER_DIR.parents[1]
ENV_FILE = SERVER_DIR / ".env"
DEFAULT_DATABASE_URL = f"sqlite:///{PROJECT_ROOT / 'data' / 'app.db'}"
_API_TOKEN_LINE = re.compile(r"^\s*(?:export\s+)?API_TOKEN\s*=")


class Settings(BaseSettings):
    """从 packages/server/.env 与环境变量读取配置。"""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    deepseek_api_key: str | None = None
    api_token: str = "change-me"
    database_url: str = DEFAULT_DATABASE_URL


@lru_cache
def get_settings() -> Settings:
    return Settings()


def set_api_token(token: str) -> None:
    """把新的接入令牌写回 .env 并刷新缓存，后续请求立即按新令牌校验。"""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    updated: list[str] = []
    replaced = False
    for line in lines:
        if _API_TOKEN_LINE.match(line):
            if not replaced:
                updated.append(f"API_TOKEN={token}")
                replaced = True
            continue
        updated.append(line)
    if not replaced:
        updated.append(f"API_TOKEN={token}")
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    ENV_FILE.write_text("\n".join(updated) + "\n", encoding="utf-8")
    os.environ["API_TOKEN"] = token
    get_settings.cache_clear()
