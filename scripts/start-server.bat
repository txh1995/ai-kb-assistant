@echo off
rem 双击启动本地服务端（仅监听 127.0.0.1）
cd /d "%~dp0..\packages\server"
uv run uvicorn ai_kb_assistant.api.app:app --host 127.0.0.1 --port 8000
