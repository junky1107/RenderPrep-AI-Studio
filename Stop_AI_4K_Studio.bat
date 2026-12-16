@echo off
chcp 65001 >nul
echo Dang tat ULTRA4K PRO Studio...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :7860 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>&1
)
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe' OR Name='brave.exe'\" | Where-Object { $_.CommandLine -like '*studio_app_window*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
echo [OK] Da dung cua so ung dung va may chu AI 4K Studio thanh cong!
timeout /t 2 /nobreak >nul
