@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch_desktop_app.ps1" %*
set "FG_EXIT_CODE=%ERRORLEVEL%"
if not "%FG_EXIT_CODE%"=="0" (
  echo.
  echo Launch failed with exit code %FG_EXIT_CODE%.
  pause
)
exit /b %FG_EXIT_CODE%
