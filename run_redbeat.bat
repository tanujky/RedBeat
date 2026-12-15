@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo [RedBeat Elite v2.0] Starting plug-and-play launcher...
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py %*
) else (
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -3 main.py %*
    ) else (
        python main.py %*
    )
)

if errorlevel 1 (
    echo.
    echo [RedBeat Elite] Exited with error code %errorlevel%.
    pause
)
endlocal
