"""SQLModel 数据表定义。"""

from datetime import datetime, timezone

from sqlalchemy import Index
from sqlmodel import Field, SQLModel


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionModel(SQLModel, table=True):
    __tablename__ = "sessions"

    id: str = Field(primary_key=True)
    title: str
    model: str
    summary: str | None = None
    created_at: str = Field(default_factory=utcnow, index=True)
    updated_at: str = Field(default_factory=utcnow, index=True)


class Message(SQLModel, table=True):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_session_created", "session_id", "created_at"),)

    id: str = Field(primary_key=True)
    session_id: str = Field(foreign_key="sessions.id", index=True)
    role: str
    content: str
    reasoning: str | None = None
    status: str = "done"
    created_at: str = Field(default_factory=utcnow, index=True)


class Setting(SQLModel, table=True):
    __tablename__ = "settings"

    key: str = Field(primary_key=True)
    value: str


class ApiProvider(SQLModel, table=True):
    __tablename__ = "api_providers"

    id: str = Field(primary_key=True)
    type: str
    name: str
    base_url: str
    model: str
    api_key_enc: str | None = None


class FileRecord(SQLModel, table=True):
    __tablename__ = "files"

    id: str = Field(primary_key=True)
    session_id: str = Field(foreign_key="sessions.id", index=True)
    filename: str
    summary: str | None = None
    created_at: str = Field(default_factory=utcnow)


class Shortcut(SQLModel, table=True):
    __tablename__ = "shortcuts"

    action: str = Field(primary_key=True)
    binding: str


class UsageRecord(SQLModel, table=True):
    """官方 API 调用用量记录，用于账单统计。"""

    __tablename__ = "usage_records"

    id: str = Field(primary_key=True)
    provider: str = Field(index=True)
    model: str
    promptTokens: int = 0
    completionTokens: int = 0
    amount: float = 0.0
    createdAt: str = Field(default_factory=utcnow, index=True)
