@echo off
chcp 65001 > nul
echo ==========================================================
echo        STUDIO AI 4K UPSCALER - KHỞI ĐỘNG DOCKER
echo ==========================================================

docker info > nul 2>&1
if %errorlevel% neq 0 (
    echo [!] Docker Desktop chưa được bật. Vui lòng mở Docker Desktop trước!
    pause
    exit /b 1
)

echo Đang kiểm tra cấu hình NVIDIA GPU...
docker run --rm --gpus all alpine:3.20 echo "GPU OK" > nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] Chạy container với chế độ tăng tốc NVIDIA GPU RTX 3050...
    docker compose up -d --build
) else (
    echo [INFO] Chạy container với cấu hình CPU...
    docker compose -f docker-compose.cpu.yml up -d --build
)

echo.
echo ==========================================================
echo  [OK] HỆ THỐNG ĐÃ KHỞI CHẠY THÀNH CÔNG!
echo  Mở trình duyệt tại địa chỉ:
echo    http://localhost:7860
echo ==========================================================
start http://localhost:7860
pause
