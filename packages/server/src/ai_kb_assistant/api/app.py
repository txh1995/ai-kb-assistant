"""FastAPI 实例与路由注册。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from ..db.session import init_db
from .routers import billing, chat, sessions, settings, tools


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="DeepSeek Assistant", version="1.2.0", lifespan=lifespan)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}


for module in (chat, sessions, settings, tools, billing):
    app.include_router(module.router)
