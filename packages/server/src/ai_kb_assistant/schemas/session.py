"""会话接口的 Pydantic 模型。"""

from pydantic import BaseModel, ConfigDict


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    model: str
    summary: str | None = None
    created_at: str
    updated_at: str
