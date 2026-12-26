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
├─ core/                # llm（端点适配与官方接入）/ ocr 服务封装
├─ schemas/             # Pydantic 请求响应模型
└─ config.py            # .env 配置加载
tests/                  # 后端测试
```

## 启动

- Windows：双击仓库根目录 `scripts/start-server.bat`，脚本会自动检查 uv 与 Python 依赖，缺失时自动安装后启动后端。
- macOS / Linux：执行 `bash scripts/start-server.sh`，同样会自动检查并安装缺失依赖。
- 手动启动：

```bash
uv sync
cp .env.example .env
uv run uvicorn ai_kb_assistant.api.app:app --host 127.0.0.1 --port 8000 --reload
```

- 配置：`API_TOKEN` 与扩展 options 页一致；官方模型接入优先在设置页配置任意厂商（OpenAI 兼容或 Anthropic），也可用 `OFFICIAL_API_KEY` / `OFFICIAL_BASE_URL` / `OFFICIAL_MODEL` 作兜底（兼容旧名 `DEEPSEEK_API_KEY`）。
- 数据：`DATABASE_URL` 默认指向仓库根 `data/app.db`，首次启动时自动建表。
- 协议：`http://127.0.0.1:8000/openapi.json`，前端类型由仓库根 `pnpm protocol` 生成。
- 测试：`uv run python -m unittest discover -s tests`。
