"""DeepSeek Assistant 本地 FastAPI 后端。"""

import uvicorn


def main() -> None:
    uvicorn.run("ai_kb_assistant.api.app:app", host="127.0.0.1", port=8000, reload=True)
