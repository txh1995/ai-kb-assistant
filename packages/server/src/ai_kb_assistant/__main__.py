"""python -m ai_kb_assistant 的直接启动入口。"""

import uvicorn

if __name__ == "__main__":
    uvicorn.run("ai_kb_assistant.api.app:app", host="127.0.0.1", port=8000, reload=True)
