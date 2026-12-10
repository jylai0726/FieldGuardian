@echo off
chcp 65001 >nul
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch_desktop.ps1" %*
set "FG_EXIT_CODE=%ERRORLEVEL%"
echo.
pause
exit /b %FG_EXIT_CODE%
