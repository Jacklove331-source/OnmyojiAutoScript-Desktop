@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "toolkit\python.exe" (
    echo [FAIL] toolkit\python.exe not found. Run this from the OAS repo root.
    pause
    exit /b 1
)

echo ============================================================
echo  OAS Asset Annotator - standalone mode
echo  Repo: %CD%
echo  It only serves /tool/annotator and does NOT start any instance.
echo ============================================================
echo.

toolkit\python.exe dev_tools\annotator_standalone.py %*
if errorlevel 1 (
    echo.
    echo [FAIL] annotator exited with an error. Check the messages above.
)
echo.
echo Service stopped. Press any key to close.
pause >nul
