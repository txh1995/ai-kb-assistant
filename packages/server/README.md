# ai-kb-assistant server

本地 FastAPI 服务端。由仓库根的 `pnpm dev:server` 或根目录 `scripts/start-server.bat` 启动。

```bash
uv sync          # 安装依赖
uv run uvicorn ai_kb_assistant.api.app:app --host 127.0.0.1 --port 8000 --reload
```

- 配置：复制 `.env.example` 为 `.env`（API Key、本地令牌、数据库地址）
- 数据：SQLite，落在 `data/`（已 gitignore）
- 协议：`http://127.0.0.1:8000/openapi.json`，前端类型由 `packages/shared` 的 `pnpm protocol` 生成
