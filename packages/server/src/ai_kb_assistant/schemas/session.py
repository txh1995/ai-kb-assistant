"""会话接口的 Pydantic 模型（字段命名与扩展共享类型保持一致）。"""

from pydantic import BaseModel

from .settings import ProviderType


class SessionRead(BaseModel):
    id: str
    title: str
    model: str
    provider: ProviderType | None = None
    summary: str | None = None
    createdAt: str
    updatedAt: str


class SessionCreate(BaseModel):
    title: str | None = None
    model: str | None = None


class SessionUpdate(BaseModel):
    title: str | None = None
    model: str | None = None
    summary: str | None = None


class MessageRead(BaseModel):
    id: str
    sessionId: str
    role: str
    content: str
    reasoning: str | None = None
    status: str
    createdAt: str


class SessionDetail(BaseModel):
    session: SessionRead
    messages: list[MessageRead]
