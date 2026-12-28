@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "SYSTEMDRIVE=C:"

echo ==================================================
echo   农田卫士 FieldGuardian · 本地 Web 工作台
echo   默认地址: http://127.0.0.1:5000
echo   默认账号: 404  /  密码: 123456
echo ==================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m fieldguardian serve --open-browser --with-phone-gateway %*
) else (
    uv sync && uv run fg serve --open-browser --with-phone-gateway %*
)

if errorlevel 1 (
    echo.
    echo 服务已退出或启动失败，请查看上方日志。
    pause
    exit /b 1
)
exit /b 0
