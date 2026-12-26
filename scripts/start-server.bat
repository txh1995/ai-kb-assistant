@echo off
setlocal
chcp 65001 >nul
title AI Assistant 本地服务

cd /d "%~dp0..\packages\server"
if errorlevel 1 (
  echo [错误] 未找到 packages\server 目录，请确认脚本位于项目的 scripts 目录中。
  pause
  exit /b 1
)

call :find_uv
if not defined UV_CMD (
  echo [提示] 未检测到 uv，正在自动安装 uv...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
  call :find_uv
)
if not defined UV_CMD (
  echo [错误] uv 自动安装失败，请手动安装后重试：https://docs.astral.sh/uv/
  pause
  exit /b 1
)

if not exist ".env" if exist ".env.example" (
  copy /Y ".env.example" ".env" >nul
  echo [提示] 已根据 .env.example 生成 .env，可在其中修改 API Token。
)

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto :install_deps
"%PY%" -c "import sys; assert sys.version_info >= (3, 12); import fastapi, uvicorn, sqlmodel, sqlalchemy, PIL, pydantic_settings, rapidocr_onnxruntime" >nul 2>nul
if not errorlevel 1 goto :run

:install_deps
echo [提示] 检测到后端依赖未安装或不完整，正在安装依赖（首次需要联网）...
"%UV_CMD%" sync
if errorlevel 1 (
  echo [错误] 依赖安装失败，请检查网络连接后重试。
  pause
  exit /b 1
)
if not exist "%PY%" (
  echo [错误] 依赖安装完成但未找到虚拟环境，请检查 packages\server 配置。
  pause
  exit /b 1
)

:run
echo [提示] 依赖检查完成，正在启动本地后端：http://127.0.0.1:8000
echo [提示] 请保持本窗口运行，按 Ctrl+C 可停止服务。
"%PY%" -m uvicorn ai_kb_assistant.api.app:app --host 127.0.0.1 --port 8000
echo.
echo 后端已停止。
pause
exit /b 0

:find_uv
set "UV_CMD="
for /f "delims=" %%i in ('where uv 2^>nul') do if not defined UV_CMD set "UV_CMD=%%i"
if not defined UV_CMD if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_CMD=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV_CMD if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "UV_CMD=%USERPROFILE%\.cargo\bin\uv.exe"
if not defined UV_CMD if exist "%LOCALAPPDATA%\Programs\uv\uv.exe" set "UV_CMD=%LOCALAPPDATA%\Programs\uv\uv.exe"
exit /b 0
