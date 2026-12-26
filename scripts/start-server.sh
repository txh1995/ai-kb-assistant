#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../packages/server"

if ! command -v uv >/dev/null 2>&1; then
  if [ -x "$HOME/.local/bin/uv" ]; then
    export PATH="$HOME/.local/bin:$PATH"
  elif [ -x "$HOME/.cargo/bin/uv" ]; then
    export PATH="$HOME/.cargo/bin:$PATH"
  fi
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "[提示] 未检测到 uv，正在自动安装 uv..."
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
  else
    wget -qO- https://astral.sh/uv/install.sh | sh
  fi
  export PATH="$HOME/.local/bin:$PATH"
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "[错误] uv 自动安装失败，请手动安装后重试：https://docs.astral.sh/uv/"
  exit 1
fi

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "[提示] 已根据 .env.example 生成 .env，可在其中修改 API Token。"
fi

PY=".venv/bin/python"
if [ ! -x "$PY" ] || ! "$PY" -c "import sys; assert sys.version_info >= (3, 12); import fastapi, uvicorn, sqlmodel, sqlalchemy, PIL, pydantic_settings, rapidocr_onnxruntime" >/dev/null 2>&1; then
  echo "[提示] 检测到后端依赖未安装或不完整，正在安装依赖（首次需要联网）..."
  uv sync
fi

if [ ! -x "$PY" ]; then
  echo "[错误] 依赖安装完成但未找到虚拟环境，请检查 packages/server 配置。"
  exit 1
fi

echo "[提示] 依赖检查完成，正在启动本地后端：http://127.0.0.1:8000"
exec "$PY" -m uvicorn ai_kb_assistant.api.app:app --host 127.0.0.1 --port 8000
