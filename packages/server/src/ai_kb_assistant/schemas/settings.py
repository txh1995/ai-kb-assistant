"""设置接口 Pydantic 模型。"""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class ProviderType(str, Enum):
    local = "local"
    official = "official"


class Theme(str, Enum):
    light = "light"
    dark = "dark"


class ShortcutAction(str, Enum):
    capture_ocr = "capture_ocr"
    capture_translate = "capture_translate"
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


class GeneralSettingsWrite(BaseModel):
    providers: list[ProviderWrite] = Field(min_length=1)
    wordSelectionAssistant: bool = True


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
