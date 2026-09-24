FROM python:3.11-slim

# Ngăn prompt tương tác và buffer log Python
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Cài đặt các gói hệ thống cần thiết
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Cài đặt PyTorch với CUDA 12.4 (hỗ trợ NVIDIA RTX 3050 & các dòng card hiện đại)
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cu124

# Cài đặt các thư viện phụ thuộc
COPY requirements.txt .
RUN grep -v -E "^torch" requirements.txt > requirements-docker.txt && \
    pip install --no-cache-dir -r requirements-docker.txt

# Tạo các thư mục lưu trữ
RUN mkdir -p /app/models /app/inputs /app/outputs /app/temp

# Copy toàn bộ mã nguồn ứng dụng
COPY app /app/app

# Cổng truy cập Web UI
EXPOSE 7860

# Khởi chạy server FastAPI
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]
