"""聊天接口的 Pydantic 模型。"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ChatAttachment(BaseModel):
    name: str = ""
    kind: Literal["text", "image", "file"] = "text"
    content: str = ""


class ChatRequest(BaseModel):
    session_id: str | None = None
    content: str = Field(min_length=1)
    context: str | None = None
    deep_thinking: bool = False
    web_search: bool = False
    model: str | None = None
    provider: Literal["local", "official"] | None = None
    reasoning_level: str | None = None
    context_size: int | None = Field(default=None, ge=512)
    attachments: list[ChatAttachment] = Field(default_factory=list)


class StopRequest(BaseModel):
    session_id: str


class ModelRead(BaseModel):
    id: str
    name: str
    reasoning: bool = False
    providerId: str | None = None
    providerName: str | None = None


class BrowserElement(BaseModel):
    index: int
    tag: str = ""
    text: str = ""
    type: str = ""
    href: str | None = None
    checked: bool | None = None
    selected: str | None = None
    disabled: bool | None = None
    expanded: bool | None = None


class BrowserPageSnapshot(BaseModel):
    url: str = ""
    title: str = ""
    text: str = ""
    elements: list[BrowserElement] = Field(default_factory=list)


class BrowserPlanRequest(BaseModel):
    task: str = Field(min_length=1)
    page: BrowserPageSnapshot = Field(default_factory=BrowserPageSnapshot)
    model: str | None = None
    provider: Literal["local", "official"] | None = None


class BrowserStep(BaseModel):
    action: Literal[
        "click",
        "input",
        "select",
        "hover",
        "press",
        "scroll",
        "navigate",
        "back",
        "wait",
        "extract",
    ]
    target: str | None = None
    text: str | None = None
    value: str | None = None
    url: str | None = None
    reason: str = ""
    sensitive: bool = False

    @field_validator("target", "text", "value", "url", mode="before")
    @classmethod
    def coerce_scalar(cls, value: object) -> object:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        return value


class BrowserPlanRead(BaseModel):
    summary: str = ""
    steps: list[BrowserStep] = Field(default_factory=list)
