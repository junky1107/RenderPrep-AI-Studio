@echo off
chcp 65001 >nul
title Studio AI 4K Upscaler - Portable Launcher
cd /d "%~dp0"

if exist "Upgrade4K_Portable\Chay_AI_4K_Studio.bat" (
    cd Upgrade4K_Portable
    call Chay_AI_4K_Studio.bat
) else (
    echo [!] Khong tim thay thu muc Upgrade4K_Portable!
    pause
)
