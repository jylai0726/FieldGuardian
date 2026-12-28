@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "SYSTEMDRIVE=C:"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m fieldguardian desktop %*
    exit /b 0
)

where uv >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 .venv 虚拟环境或 uv 命令，请先安装 uv 并执行 uv sync。
    pause
    exit /b 1
)

echo 首次运行，正在通过 uv 同步依赖并启动农田卫士原生桌面端...
uv sync && uv run fg desktop %*
if errorlevel 1 (
    echo.
    echo 桌面端启动失败，请检查上方错误信息。
    pause
    exit /b 1
)
exit /b 0
