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
│   ├── processor.py            # Bộ xử lý Cắt ảnh (-crop) & Giảm dung lượng (-downsize) chuẩn Photoshop Q8
│   ├── upscaler.py             # Bộ xử lý Super-Resolution & Tiled inference
│   ├── color_fix.py            # Thuật toán khóa màu YCbCr & LAB Reinhard
│   ├── config.py               # Cấu hình phần cứng và nạp model
│   └── static/
│       ├── index.html          # Web UI Studio
│       ├── style.css           # Giao diện tối Dark Mode Glassmorphism
│       └── app.js              # Logic Before/After và gọi API Crop & Downsize
├── models/                     # Thư mục chứa weights mô hình AI (.pth)
├── inputs/                     # Thư mục chứa ảnh gốc đã tải lên
└── outputs/                    # Thư mục lưu ảnh 4K, ảnh crop và downsize hoàn thiện
```

---

## 🎨 Hướng Dẫn Sử Dụng Giao Diện

### 1. Nâng Cấp AI Siêu Phân Giải (Tab 1 & 2)
1. **Chọn ảnh**: Kéo và thả file ảnh vào khu vực vùng kéo thả (hoặc click để chọn file).
2. **Chọn mô hình phù hợp**:
   - `4x-UltraSharp Pro`: Chuyên chất liệu thủy tinh, phản quang specular, pha lê, hoa văn siêu nét.
   - `Real-ESRGAN x4+`: Dành cho ảnh chụp thực tế, texture 3D, chân dung, đồ vật.
   - `General v3 Fast`: Tốc độ xử lý siêu nhanh (3s), khử nhiễu nén.
   - `Real-ESRGAN Anime`: Dành cho truyện tranh, hoạt hình, đồ họa vector 2D.
3. **Chọn chế độ màu**: Mặc định là **Khóa màu YCbCr** (khuyên dùng để giữ nguyên 100% màu sắc gốc).
4. **Chọn độ phân giải đích**: Chọn `4K UHD (3840px)` hoặc `Scale 4X`.
5. **Nhấn "BẮT ĐẦU NÂNG CẤP 4K"**: Chờ vài giây để AI xử lý.
6. **So sánh & Tải về**: Kéo thanh trượt Before/After, sau đó bấm nút **Tải Ảnh 4K**.

### 2. Xử Lý Crop & Downsize Chuẩn Màu (Tab 3 Mới)
Hệ thống cho phép đưa vào 1 ảnh gốc (hoặc hàng loạt ảnh) và tự động xuất ra 2 file chuẩn chất lượng:
1. **File 1 (`<tên_gốc>-crop.jpg`)**:
   - Cắt vuông 1:1 từ tâm (Center Square) theo cạnh nhỏ nhất `min(W, H)`, giữ trọn độ nét tối đa.
2. **File 2 (`<tên_gốc>-downsize.jpg`)**:
   - **Giữ nguyên 100% độ phân giải gốc** (W × H không đổi 1 pixel nào).
   - Tối ưu hóa bảng lượng tử hóa (Photoshop Quality 8) kết hợp tối ưu Huffman, giảm ~40% dung lượng file.
3. **Bảo toàn màu sắc tuyệt đối (Zero Color Drift)**:
   - Sử dụng **Subsampling 4:4:4** (không nén suy hao kênh màu Chroma).
   - Bảo lưu nguyên vẹn **Profile Màu ICC gốc** (sRGB IEC61966-2.1 / Display P3).
   - Tự động lưu 2 file vào thư mục `outputs/`, hỗ trợ tải gói ZIP 1-click hoặc tải từng file.

## Studio Vật Liệu 3D

- Tab Studio có raster preview và progressive GPU path tracing để soi vật liệu khi chỉnh. Path tracing hội tụ dần trong lúc camera và thông số đứng yên; đây là preview tương tác, không phải Corona Realtime.
- Nút **Render thực tế** hỗ trợ hai engine final: Blender 4.5.14/Cycles local và Corona native qua 3ds Max Batch. Job lưu engine đã chọn, có theo dõi tiến độ, hủy và tải ảnh khi hoàn tất; Corona không tự chuyển sang Cycles nếu thiếu runtime hoặc license.
- Corona chỉ chạy khi preflight tìm thấy `3dsmaxbatch.exe` và plugin Corona; engine này hiện dành cho render final bấm thủ công, còn preview tương tác vẫn chạy WebGL/Cycles. Ứng dụng không kèm 3ds Max, Corona hoặc license. Corona tone mapping được tắt theo yêu cầu.
- Scene Corona hiện được dựng từ preset studio của ứng dụng và chỉ hỗ trợ quả cầu. Chuyển đổi cường độ đèn từ Cycles sang Corona còn xấp xỉ; chưa chứng nhận ảnh khớp scene `.max` bên ngoài cho tới khi chạy đối chứng trong đúng phiên bản Max/Corona với scene và map tham chiếu.
- Mỗi vật liệu lưu riêng Base Color, Bump/Height, Normal, Noise, Level, Roughness, Bump, IOR và scale vân 1.0x–3.0x bước 0.1. Người dùng xác nhận 2x là vân lớn gấp đôi. Noise mặc định nối Refraction Amount và có thể chọn cổng khác.
- Tài liệu vật liệu và job được lưu bền trong `data/`; portable path bên trong gói được phân giải theo thư mục đang chạy. Gói exporter có adapter Corona Physical/Legacy, V-Ray, SketchUp và hướng dẫn nhập PBR cho D5; script native cần được xác nhận trong đúng phiên bản host/plugin. D5 manifest chỉ là hướng dẫn map, không phải `.d5mat` native.
- Đã thử Cycles GPU trên RTX 3050 6 GB, gồm render 4K kiểm tra ổn định ở sample thấp. Kết quả này chưa chứng nhận tốc độ realtime hay chất lượng final ở 4K nhiều sample trên mọi GPU 6 GB.
- Dùng local trên máy tin cậy. Không bật `Publish_Online_ngrok.bat` ra mạng công cộng khi ứng dụng chưa có đăng nhập và phân quyền.
