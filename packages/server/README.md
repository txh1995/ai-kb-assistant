# ai-kb-assistant server

本地 FastAPI 后端。由仓库根 `pnpm dev:server` 或 `pnpm dev` 启动，仅监听 `127.0.0.1:8000`。

## 目录结构

```text
src/ai_kb_assistant/
├─ api/
│  ├─ app.py            # FastAPI 实例、健康检查与路由注册
│  ├─ deps.py           # X-API-Token 鉴权依赖
│  └─ routers/          # chat / sessions / settings / tools / billing
├─ db/                  # SQLModel 实体、引擎与会话工厂
├─ core/                # llm（Ollama/官方 API）/ ocr / search 服务封装
├─ schemas/             # Pydantic 请求响应模型
└─ config.py            # .env 配置加载
tests/                  # 后端测试
```

## 启动

```bash
uv sync
cp .env.example .env
uv run uvicorn ai_kb_assistant.api.app:app --host 127.0.0.1 --port 8000 --reload
```

- 配置：`API_TOKEN` 与扩展 options 页一致；官方模式才需要 `DEEPSEEK_API_KEY`。
- 数据：`DATABASE_URL` 默认指向仓库根 `data/app.db`，可用 `uv run python scripts/init_db.py` 初始化。
- 协议：`http://127.0.0.1:8000/openapi.json`，前端类型由仓库根 `pnpm protocol` 生成。
- 测试：`uv run python -m unittest discover -s tests`。
