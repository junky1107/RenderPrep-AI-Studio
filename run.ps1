# Script 1-Click Khởi Động Container Docker Nâng Cấp Ảnh 4K
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "       STUDIO AI 4K UPSCALER - KHỞI ĐỘNG DOCKER" -ForegroundColor Yellow
Write-Host "==========================================================" -ForegroundColor Cyan

# Kiểm tra Docker đã chạy chưa
$dockerStatus = docker info 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "[!] Docker Desktop chưa được bật. Vui lòng mở Docker Desktop trước!" -ForegroundColor Red
    pause
    exit 1
}

# Kiểm tra NVIDIA GPU
$hasGpu = docker run --rm --gpus all alpine:3.20 echo "GPU OK" 2>&1
if ($LASTEXITCODE -eq 0) {
    Write-Host "[✓] Phát hiện hỗ trợ NVIDIA GPU trong Docker. Khởi động với GPU RTX 3050..." -ForegroundColor Green
    docker compose up -d --build
} else {
    Write-Host "[i] Không phát hiện NVIDIA Container Toolkit hoặc đang dùng CPU mode. Khởi động chế độ CPU..." -ForegroundColor Yellow
    docker compose -f docker-compose.cpu.yml up -d --build
}

if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "==========================================================" -ForegroundColor Green
    Write-Host " [✓] HỆ THỐNG ĐÃ SẴN SÀNG!" -ForegroundColor Green
    Write-Host " Hãy mở trình duyệt và truy cập:" -ForegroundColor Cyan
    Write-Host "   >>> http://localhost:7860 <<<" -ForegroundColor Yellow
    Write-Host "==========================================================" -ForegroundColor Green
    Start-Process "http://localhost:7860"
} else {
    Write-Host "[!] Có lỗi xảy ra trong quá trình khởi động container." -ForegroundColor Red
}
