"""聊天接口的 Pydantic 模型。"""

from typing import Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1)
    provider: Literal["local", "official"] = "local"
    model: str | None = None
    deep_thinking: bool = False


class ChatAck(BaseModel):
    session_id: str
    message_id: str


class ModelRead(BaseModel):
    id: str
    name: str
    reasoning: bool = False
    providerId: str | None = None
    providerName: str | None = None
