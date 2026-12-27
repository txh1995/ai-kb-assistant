"""FastAPI 实例与路由注册。"""

import json
import urllib.error
import urllib.request
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError

from ..db.session import init_db
from .deps import verify_api_token
from .errors import (
    http_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from .routers import billing, browser, chat, sessions, settings, tools

RELEASES_API = "https://api.github.com/repos/txh1995/ai-kb-assistant/releases/latest"
RELEASES_URL = "https://github.com/txh1995/ai-kb-assistant/releases"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="AI Assistant", version="1.3.1", lifespan=lifespan)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "version": app.version}


@app.get("/updates/latest", tags=["system"], dependencies=[Depends(verify_api_token)])
def latest_release() -> dict[str, str | None]:
    """由本地后端代理查询 GitHub Releases 最新版本，扩展不直连公网。"""
    try:
        request = urllib.request.Request(
            RELEASES_API,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "ai-kb-assistant",
            },
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))
        tag = str(body.get("tag_name") or "").strip()
        return {
            "version": tag.lstrip("vV") or None,
            "url": str(body.get("html_url") or RELEASES_URL),
            "publishedAt": body.get("published_at"),
            "reason": None,
        }
    except urllib.error.HTTPError as error:
        reason = "no_releases" if error.code == 404 else "network"
        return {"version": None, "url": RELEASES_URL, "publishedAt": None, "reason": reason}
    except (OSError, ValueError):
        return {"version": None, "url": RELEASES_URL, "publishedAt": None, "reason": "network"}


for module in (chat, sessions, settings, tools, billing, browser):
    app.include_router(module.router)
app.include_router(tools.file_router)
