"""本地后端配置加载。"""

import os
import re
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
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

    official_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OFFICIAL_API_KEY", "DEEPSEEK_API_KEY"),
        description="官方模型接入兜底密钥，兼容旧名 DEEPSEEK_API_KEY",
    )
    official_base_url: str | None = Field(
        default=None,
        validation_alias="OFFICIAL_BASE_URL",
        description="官方模型接入兜底地址，未配置时优先使用设置页里的厂商地址",
    )
    official_model: str | None = Field(
        default=None,
        validation_alias="OFFICIAL_MODEL",
        description="官方模型接入兜底模型名",
    )
    official_image_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OFFICIAL_IMAGE_MODEL", "official_image_model"),
        description="图像重绘模型名（支持 /images/edits 的 OpenAI 兼容模型），仅在本地 AI 超分不可用时兜底重绘",
    )
    official_image_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OFFICIAL_IMAGE_BASE_URL", "official_image_base_url"),
        description="独立图像模型服务地址，可与聊天模型使用不同厂商",
    )
    official_image_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OFFICIAL_IMAGE_API_KEY", "official_image_api_key"),
        description="独立图像模型服务 API Key",
    )
    token_price_input: float | None = Field(
        default=None,
        validation_alias=AliasChoices("TOKEN_PRICE_INPUT_PER_1M", "token_price_input"),
        description="每百万输入 token 价格（人民币），用于账单金额估算",
    )
    token_price_output: float | None = Field(
        default=None,
        validation_alias=AliasChoices("TOKEN_PRICE_OUTPUT_PER_1M", "token_price_output"),
        description="每百万输出 token 价格（人民币），用于账单金额估算",
    )
    search_provider: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SEARCH_PROVIDER", "search_provider"),
        description="联网搜索来源：auto / bing / duckduckgo / tavily / serpapi",
    )
    search_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SEARCH_API_KEY", "search_api_key"),
        description="Tavily 或 SerpAPI 的搜索 API Key",
    )
    local_sr_model_path: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LOCAL_SR_MODEL_PATH", "local_sr_model_path"),
        description="本地 AI 超分 ONNX 模型路径；未配置时使用 data/models/realesr-general-x4v3.onnx",
    )
    local_sr_model_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LOCAL_SR_MODEL_URL", "local_sr_model_url"),
        description="本地 AI 超分 ONNX 模型下载地址；文件不存在时自动下载",
    )
    reasoning_extra_params: str | None = Field(
        default=None,
        validation_alias=AliasChoices("REASONING_EXTRA_PARAMS", "reasoning_extra_params"),
        description="开启深度思考时附加到上游请求的 JSON 参数，适配任意厂商自定义推理参数",
    )
    max_output_tokens: int | None = Field(
        default=None,
        validation_alias=AliasChoices("MAX_OUTPUT_TOKENS", "max_output_tokens"),
        description="可选：限制单次模型回复的最大输出 token 数",
    )
    api_token: str = "change-me"
    database_url: str = DEFAULT_DATABASE_URL

    def __init__(self, **data: object) -> None:
        # 兼容旧代码以 deepseek_api_key= 传参
        if "deepseek_api_key" in data:
            legacy = data.pop("deepseek_api_key")
            data.setdefault("official_api_key", legacy)
        super().__init__(**data)

    @property
    def deepseek_api_key(self) -> str | None:
        """旧配置名别名，逐步迁移到 official_api_key。"""
        return self.official_api_key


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
