@echo off
chcp 65001 >nul
echo Dang tat may chu AI 4K Studio...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :7860 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>&1
)
echo [OK] Da dung tien trinh AI 4K Studio tren cong 7860 thanh cong!
timeout /t 2 /nobreak >nul
