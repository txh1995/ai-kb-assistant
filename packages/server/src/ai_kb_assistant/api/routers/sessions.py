"""会话路由：列表、详情、新建、更新与删除。"""

import uuid
from datetime import date, datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlmodel import Session as DBSession
from sqlmodel import col, select

from ...config import Settings, get_settings
from ...core.settings import load_settings
from ...db.models import Message, SessionModel, utcnow
from ...db.session import get_session
from ...schemas import (
    MessageRead,
    SessionCreate,
    SessionDetail,
    SessionRead,
    SessionUpdate,
)
from ..deps import verify_api_token
from ..errors import api_error

router = APIRouter(
    prefix="/sessions",
    tags=["sessions"],
    dependencies=[Depends(verify_api_token)],
)


def _to_read(row: SessionModel) -> SessionRead:
    return SessionRead(
        id=row.id,
        title=row.title,
        model=row.model,
        summary=row.summary,
        createdAt=row.created_at,
        updatedAt=row.updated_at,
    )


def _to_message_read(row: Message) -> MessageRead:
    return MessageRead(
        id=row.id,
        sessionId=row.session_id,
        role=row.role,
        content=row.content,
        reasoning=row.reasoning,
        status=row.status,
        createdAt=row.created_at,
    )


def _matches_group(updated_at: str, group: str, today: date) -> bool:
    try:
        day = date.fromisoformat(updated_at[:10])
    except ValueError:
        return False
    delta = (today - day).days
    if group == "today":
        return delta <= 0
    if group == "yesterday":
        return delta == 1
    if group == "earlier":
        return delta >= 2
    return True


@router.get("", response_model=list[SessionRead])
def list_sessions(
    keyword: Annotated[str | None, Query()] = None,
    group: Annotated[str | None, Query()] = None,
    db: DBSession = Depends(get_session),
) -> list[SessionRead]:
    rows = db.exec(select(SessionModel).order_by(col(SessionModel.updated_at).desc())).all()
    kw = keyword.strip().lower() if keyword else ""
    today = datetime.now(timezone.utc).date()
    result: list[SessionRead] = []
    for row in rows:
        if kw and kw not in row.title.lower() and kw not in (row.summary or "").lower():
            continue
        if group and not _matches_group(row.updated_at, group, today):
            continue
        result.append(_to_read(row))
    return result


@router.post("", response_model=SessionRead, status_code=status.HTTP_201_CREATED)
def create_session(
    payload: SessionCreate | None = None,
    db: DBSession = Depends(get_session),
    config: Settings = Depends(get_settings),
) -> SessionRead:
    body = payload or SessionCreate()
    model = body.model or load_settings(db, config.api_token).model.model
    row = SessionModel(
        id=str(uuid.uuid4()),
        title=body.title or "新会话",
        model=model,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_read(row)


@router.get("/{session_id}", response_model=SessionDetail)
def get_session_detail(
    session_id: str,
    db: DBSession = Depends(get_session),
) -> SessionDetail:
    row = db.get(SessionModel, session_id)
    if not row:
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "SESSION_NOT_FOUND",
            "会话不存在或已被删除",
        )
    messages = db.exec(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(col(Message.created_at).asc())
    ).all()
    return SessionDetail(
        session=_to_read(row),
        messages=[_to_message_read(item) for item in messages],
    )


@router.patch("/{session_id}", response_model=SessionRead)
def update_session(
    session_id: str,
    payload: SessionUpdate,
    db: DBSession = Depends(get_session),
) -> SessionRead:
    row = db.get(SessionModel, session_id)
    if not row:
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "SESSION_NOT_FOUND",
            "会话不存在或已被删除",
        )
    if payload.title is not None:
        row.title = payload.title
    if payload.model is not None:
        row.model = payload.model
    if payload.summary is not None:
        row.summary = payload.summary
    row.updated_at = utcnow()
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_read(row)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: str,
    db: DBSession = Depends(get_session),
) -> None:
    row = db.get(SessionModel, session_id)
    if not row:
        raise api_error(
            status.HTTP_404_NOT_FOUND,
            "SESSION_NOT_FOUND",
            "会话不存在或已被删除",
        )
    messages = db.exec(select(Message).where(Message.session_id == session_id)).all()
    for item in messages:
        db.delete(item)
    db.delete(row)
    db.commit()
