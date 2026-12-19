@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m bd2guide
) else (
    where pythonw >nul 2>nul
    if errorlevel 1 (
        start "" python -m bd2guide
    ) else (
        start "" pythonw -m bd2guide
    )
)
