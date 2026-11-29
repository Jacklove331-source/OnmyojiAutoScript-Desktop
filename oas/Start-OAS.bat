@echo off
setlocal
cd /d "%~dp0"
set "PYTHONNOUSERSITE=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "GIT_CEILING_DIRECTORIES=%~dp0"
if not exist "toolkit\python.exe" (
  echo Please extract the entire ZIP before starting OAS.
  pause
  exit /b 1
)
"toolkit\python.exe" "initialize_oas.py"
if errorlevel 1 (
  pause
  exit /b 1
)
echo Starting OAS backend on http://127.0.0.1:22288
echo Keep this window open while using OASX. Press Ctrl+C to stop.
"toolkit\python.exe" -u "server.py" --host 127.0.0.1 --port 22288 %*
pause
