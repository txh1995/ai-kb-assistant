"""SQLite 引擎与会话工厂。"""

from collections.abc import Iterator

from sqlmodel import Session as DBSession
from sqlmodel import SQLModel, create_engine

from ..config import get_settings

_database_url = get_settings().database_url
_connect_args = {"check_same_thread": False} if _database_url.startswith("sqlite") else {}
engine = create_engine(_database_url, connect_args=_connect_args)


def init_db() -> None:
    """建表。生产化时改为 Alembic 迁移。"""
    from . import models  # noqa: F401

    SQLModel.metadata.create_all(engine)


def get_session() -> Iterator[DBSession]:
    with DBSession(engine) as session:
        yield session
