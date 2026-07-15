@echo off
REM Launch from this folder (works after rename ToolRemoteAI -> DRemoteAI)
cd /d "%~dp0"
title DRemoteAI Host Launcher
REM Avoid Python charmap errors on some Windows locales
chcp 65001 >nul 2>&1
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set PYTHONLEGACYWINDOWSSTDIO=0
echo ============================================
echo   DRemoteAI Host - dang mo app...
echo ============================================
if not exist ".venv\Scripts\python.exe" (
  echo [!] Chua co venv. Dang tao...
  python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
REM start detaches GUI so it survives if this console closes
start "DRemoteAI Host" /D "%~dp0" ".venv\Scripts\python.exe" host_app.py
echo.
echo Neu khong thay cua so: Alt+Tab tim "DRemoteAI Host"
echo.
timeout /t 3 >nul
