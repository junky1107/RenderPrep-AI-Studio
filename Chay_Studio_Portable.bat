@echo off
chcp 65001 >nul
cd /d "%~dp0"

if exist "Upgrade4K_Portable\RenderPrepAIStudio.exe" (
    cd /d "%~dp0Upgrade4K_Portable"
    start "" "RenderPrepAIStudio.exe"
    exit /b 0
)

if exist "Upgrade4K_Portable\python_embeded\pythonw.exe" (
    cd /d "%~dp0Upgrade4K_Portable"
    set PYTHONPATH=%CD%
    start "" "python_embeded\pythonw.exe" -m app.desktop_launcher
    exit /b 0
) else (
    echo [!] Khong tim thay thu muc Upgrade4K_Portable!
    pause
    exit /b 1
)
