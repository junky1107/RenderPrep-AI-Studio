# 🚀 Dự Án AI 4K Upscaler Studio (Docker Desktop)

Hệ thống nâng cấp ảnh lên độ phân giải **4K UHD (3840px)** chuyên nghiệp được đóng gói trọn gói trong Docker Container, tích hợp mạng nơ-ron AI **Real-ESRGAN** và thuật toán **Khóa màu YCbCr Chroma-Lock (Zero Color Drift)** giúp hình ảnh giữ nguyên 100% màu sắc gốc và đạt độ nét chi tiết tối đa.

---

## ✨ Điểm Nổi Bật Của Hệ Thống

1. **Khóa Màu Chuẩn Tuyệt Đối (Zero Color Shift)**:
   - Các mô hình AI Super-Resolution thông thường (GANs) thường tự ý biến đổi sắc độ hoặc ám vàng/lạnh.
   - Hệ thống áp dụng thuật toán phân tách kênh **YCbCr**: Kênh **Y (Độ sáng & Cấu trúc chi tiết)** được AI tái tạo lên 4K sắc lẹm, trong khi hai kênh **Cb & Cr (Toàn bộ sắc thái màu)** được khóa giữ nguyên vẹn từ ảnh gốc. Nhờ đó ảnh sau nâng cấp chuẩn màu 100%.

2. **Siêu Chi Tiết & Tối Ưu Cho Card NVIDIA RTX 3050 (6GB VRAM)**:
   - Tích hợp bộ nạp mô hình **Spandrel** hiện đại nhất.
   - Cơ chế chia mảnh thông minh (**Tiled Inference**) kết hợp hòa trộn viền mờ (feathering blend) giúp render ảnh 4K mượt mà mà không bao giờ bị tràn bộ nhớ VRAM.
   - Tự động nhận diện GPU NVIDIA CUDA hoặc chuyển đổi sang CPU khi cần.

3. **Giao Diện Studio So Sánh Trực Quan (Interactive Before/After Split Slider)**:
   - Thanh trượt so sánh chia đôi màn hình giúp bạn soi từng thớ vải, hạt ảnh, nét chữ sắc nét ở độ phân giải 4K so với ảnh gốc.
   - Hỗ trợ kéo & thả (Drag & Drop), hiển thị thông số độ phân giải, thời gian render và chỉ số bảo toàn màu sắc.
   - Hỗ trợ xuất ảnh **PNG (Lossless nét nhất)**, **JPG**, hoặc **WebP**.

4. **Xử Lý Hàng Loạt (Batch Processing)**:
   - Chọn cùng lúc nhiều ảnh để hệ thống tự động xử lý lần lượt theo hàng đợi.

5. **Lưu Trữ Đồng Bộ Trực Tiếp Vào Máy Tính**:
   - Mọi ảnh gốc và ảnh 4K sau khi nâng cấp đều được mount ra các thư mục `inputs/` và `outputs/` ngay tại thư mục dự án trên ổ đĩa của bạn.

---

## 🛠️ Yêu Cầu Hệ Thống

- Hệ điều hành: Windows 10/11 với **Docker Desktop** đã được cài đặt và đang chạy.
- Khuyên dùng: Card đồ họa **NVIDIA** (đã tối ưu hoàn hảo cho RTX 3050 của bạn qua WSL2).

---

## 🚀 Hướng Dẫn Khởi Chạy (1-Click)

### Cách 1: Chạy nhanh bằng script (Khuyên dùng)
- Mở PowerShell trong thư mục này và gõ:
  ```powershell
  .\run.ps1
  ```
  *(Hoặc nhấp đúp chuột vào file `run.bat`)*

Script sẽ tự động phát hiện GPU/CPU, build image Docker và tự động mở trình duyệt tới địa chỉ:
👉 **`http://localhost:7860`**

---

### Cách 2: Sử dụng lệnh Docker Compose thủ công

#### Nếu chạy với GPU NVIDIA:
```bash
docker compose up -d --build
```

#### Nếu chạy trên CPU (không dùng card rời):
```bash
docker compose -f docker-compose.cpu.yml up -d --build
```

Sau khi container khởi động xong, truy cập vào trình duyệt:
👉 **`http://localhost:7860`**

Để dừng container:
```bash
docker compose down
```

---

## 📂 Cấu Trúc Thư Mục Dự Án

```
Upgrade4k/
├── Dockerfile                  # Cấu hình container Python 3.11 + PyTorch CUDA 12.4
├── docker-compose.yml          # Chạy với NVIDIA GPU acceleration
├── docker-compose.cpu.yml      # Cấu hình dự phòng chạy CPU
├── requirements.txt            # Danh sách thư viện Python
├── run.ps1 / run.bat           # Script 1-click khởi chạy
├── app/
│   ├── main.py                 # FastAPI Web Server & API endpoints
│   ├── upscaler.py             # Bộ xử lý Super-Resolution & Tiled inference
│   ├── color_fix.py            # Thuật toán khóa màu YCbCr & LAB Reinhard
│   ├── config.py               # Cấu hình phần cứng và nạp model
│   └── static/
│       ├── index.html          # Web UI Studio
│       ├── style.css           # Giao diện tối Dark Mode Glassmorphism
│       └── app.js              # Logic thanh trượt Before/After và gọi API
├── models/                     # Thư mục chứa weights mô hình AI (.pth)
├── inputs/                     # Thư mục chứa ảnh gốc đã tải lên
└── outputs/                    # Thư mục lưu ảnh 4K hoàn thiện
```

---

## 🎨 Hướng Dẫn Sử Dụng Giao Diện

1. **Chọn ảnh**: Kéo và thả file ảnh vào khu vực vùng kéo thả (hoặc click để chọn file).
2. **Chọn mô hình phù hợp**:
   - `Real-ESRGAN x4+`: Dành cho ảnh chụp thực tế, texture 3D, chân dung, đồ vật.
   - `Real-ESRGAN Anime`: Dành cho truyện tranh, hoạt hình, đồ họa vector 2D.
   - `General v3 Fast`: Tốc độ xử lý siêu nhanh, khử nhiễu nén.
3. **Chọn chế độ màu**: Mặc định là **Khóa màu YCbCr** (khuyên dùng để giữ nguyên 100% màu sắc gốc).
4. **Chọn độ phân giải đích**: Chọn `4K UHD (3840px)` hoặc `Scale 4X`.
5. **Nhấn "BẮT ĐẦU NÂNG CẤP 4K"**: Chờ vài giây để AI xử lý.
6. **So sánh & Tải về**: Kéo thanh trượt qua lại giữa 2 ảnh để soi chi tiết độ nét 4K, sau đó bấm nút **Tải Ảnh 4K**.
