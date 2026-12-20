# DeepSeek Assistant

浏览器侧边栏 AI 助手：网页总结、截图取字/翻译、浏览器操控，支持本地 Ollama 与官方 DeepSeek API 双模式。官方 API 一律由本地后端代理，扩展不直连公网、不暴露密钥。

## 目录结构

```text
ai-kb-assistant/
├─ packages/
│  ├─ extension/          # WXT + Vue 3 浏览器扩展
│  │  └─ src/
│  │     ├─ entrypoints/  # background / sidepanel / history / options
│  │     ├─ components/   # 可复用 UI 组件
│  │     ├─ lib/          # api 客户端、storage、消息封装、主题
│  │     └─ assets/       # 全局样式
│  ├─ server/             # FastAPI 本地后端（src layout）
│  │  ├─ src/ai_kb_assistant/
│  │  │  ├─ api/          # app.py / deps.py / routers/
│  │  │  ├─ db/           # SQLModel 实体与会话工厂
│  │  │  ├─ core/         # llm / ocr / search 服务封装
│  │  │  ├─ schemas/      # Pydantic 请求响应模型
│  │  │  └─ config.py     # .env 配置加载
│  │  └─ tests/           # 后端测试
│  └─ shared/             # 由 openapi.json 生成的 TS 协议类型
├─ data/                  # SQLite 数据库文件（已 gitignore，仅保留 .gitkeep）
├─ docs/                  # 需求开发文档
└─ scripts/               # 启动脚本
```

## 本地开发

```bash
pnpm install
cp packages/server/.env.example packages/server/.env
pnpm dev
```

- 后端：`http://127.0.0.1:8000`，仅监听本机。
- 扩展：`pnpm dev:extension` 载入未打包插件；点击工具栏图标打开侧边栏；`pnpm build` 生成生产包。
- 代码检查：`pnpm lint`；自动修复：`pnpm lint:fix`。
- 类型检查：`pnpm typecheck`（Vue SFC 也纳入检查）。
- 格式检查：`pnpm format:check`；统一格式化：`pnpm format`。
- 协议：后端启动后执行 `pnpm protocol`，生成 `packages/shared/src/protocol.ts`。
- 数据库：默认落在仓库根 `data/app.db`，用 `uv run --directory packages/server python scripts/init_db.py` 初始化。

## 目录约定

- `entrypoints/history/` 是 WXT 的保留入口名，默认会生成 `chrome_url_overrides.history`。本插件只把历史会话作为普通扩展页面打开，因此 `wxt.config.ts` 通过 `build:manifestGenerated` 钩子移除该覆盖，避免劫持浏览器历史页。
- `entrypoints/options/index.html` 使用 `<meta name="manifest.open_in_tab" content="true" />` 让设置页在独立标签页打开。
- `data/` 下的数据库文件不入库；`data/.gitkeep` 用于保留目录。
