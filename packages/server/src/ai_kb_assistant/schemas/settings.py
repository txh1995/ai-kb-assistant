"""设置接口 Pydantic 模型。"""

import re
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ProviderType(str, Enum):
    local = "local"
    official = "official"


class Theme(str, Enum):
    light = "light"
    dark = "dark"


class ShortcutAction(str, Enum):
    capture_ocr = "capture_ocr"
    capture_translate = "capture_translate"
    capture_prompt = "capture_prompt"
    image_enhance = "image_enhance"
    translate_page = "translate_page"
    control_browser = "control_browser"


class ProviderRead(BaseModel):
    id: str
    type: ProviderType
    name: str
    baseUrl: str
    model: str
    apiKey: str | None = None
    apiKeyMasked: str | None = None


class ProviderWrite(BaseModel):
    id: str
    type: ProviderType
    name: str
    baseUrl: str
    model: str
    apiKey: str | None = None


class ProviderCreate(BaseModel):
    id: str | None = None
    type: ProviderType = ProviderType.official
    name: str = Field(min_length=1)
    baseUrl: str = Field(min_length=1)
    model: str = Field(min_length=1)
    apiKey: str | None = None


class GeneralSettingsRead(BaseModel):
    providers: list[ProviderRead]
    wordSelectionAssistant: bool = True
    selectionTranslate: bool = True
    documentParsingMode: Literal["local", "auto", "api"] = "auto"
    documentRichLayout: bool = True
    imageModel: str = ""
    imageProviderId: str = ""


class GeneralSettingsWrite(BaseModel):
    providers: list[ProviderWrite] = Field(min_length=1)
    wordSelectionAssistant: bool = True
    selectionTranslate: bool = True
    documentParsingMode: Literal["local", "auto", "api"] = "auto"
    documentRichLayout: bool = True
    imageModel: str = ""
    imageProviderId: str = ""


class ModelConfigRead(BaseModel):
    id: str
    model: str
    reasoningLevel: str
    providerId: str | None = None
    contextSize: int | None = None
    contextMax: int | None = None


class ModelSettingsRead(BaseModel):
    model: str
    reasoningLevel: str
    configs: list[ModelConfigRead]
    customModels: dict[str, list[str]] = Field(default_factory=dict)


class ModelSettingsWrite(BaseModel):
    model: str
    reasoningLevel: str
    configs: list[ModelConfigRead] = Field(min_length=1)
    customModels: dict[str, list[str]] = Field(default_factory=dict)


class ShortcutBindingRead(BaseModel):
    action: ShortcutAction
    binding: str


class SettingsRead(BaseModel):
    general: GeneralSettingsRead
    model: ModelSettingsRead
    shortcuts: list[ShortcutBindingRead]
    theme: Theme = Theme.light


class SettingsWrite(BaseModel):
    general: GeneralSettingsWrite
    model: ModelSettingsWrite
    shortcuts: list[ShortcutBindingRead]
    theme: Theme = Theme.light


class ResetRequest(BaseModel):
    scope: Literal["general", "model", "shortcuts", "theme"] | None = None


class ApiTokenWrite(BaseModel):
    """页面直接设置本地接入令牌；仅允许可见 ASCII，避免请求头与 .env 注入问题。"""

    apiToken: str = Field(min_length=1, max_length=256)

    @field_validator("apiToken")
    @classmethod
    def validate_api_token(cls, value: str) -> str:
        if not re.fullmatch(r"[\x21-\x7E]+", value):
            raise ValueError("API Token 仅支持不含空格的可见 ASCII 字符")
        return value


class ApiTokenRead(BaseModel):
    ok: bool = True
