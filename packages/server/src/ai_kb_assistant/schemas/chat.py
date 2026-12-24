"""聊天接口的 Pydantic 模型。"""

from typing import Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: str | None = None
    content: str = Field(min_length=1)
    context: str | None = None
    deep_thinking: bool = False
    web_search: bool = False
    model: str | None = None
    provider: Literal["local", "official"] | None = None


class StopRequest(BaseModel):
    session_id: str


class ChatAck(BaseModel):
    session_id: str
    message_id: str


class ModelRead(BaseModel):
    id: str
    name: str
    reasoning: bool = False
    providerId: str | None = None
    providerName: str | None = None
