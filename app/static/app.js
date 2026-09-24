// Studio AI 4K Upscaler — Core Frontend Logic
let currentFile = null;
let currentImageMeta = { width: 0, height: 0, name: "" };
let selectedTargetRes = "4k";
let isDraggingSlider = false;
let batchFilesQueue = [];

// Zoom & Pan state
let currentZoom = 1.0;
let currentPanX = 0;
let currentPanY = 0;
let isPanning = false;
let panStartX = 0;
let panStartY = 0;
let hasDraggedWhilePanning = false;

document.addEventListener("DOMContentLoaded", () => {
  initHardwareInfo();
  initSliderInteractions();
  initSelectionControls();
  initDragDrop();
});

// 1. Khởi tạo & Kiểm tra thông tin phần cứng
async function initHardwareInfo() {
  try {
    const res = await fetch("/api/info");
    if (!res.ok) return;
    const data = await res.json();
    const hwStatusEl = document.getElementById("hardwareStatus");
    if (data.hardware) {
      hwStatusEl.textContent = data.hardware.status || "Hệ thống sẵn sàng";
    }
  } catch (err) {
    console.warn("Không thể kết nối API /api/info", err);
    document.getElementById("hardwareStatus").textContent = "Chế độ Standalone";
  }
}

// 2. Chuyển đổi tab điều hướng
function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
  document.querySelectorAll("main, .batch-layout, .gallery-layout").forEach(el => el.style.display = "none");

  if (tabName === "single") {
    document.getElementById("tabSingle").classList.add("active");
    document.getElementById("viewSingle").style.display = "grid";
  } else if (tabName === "batch") {
    document.getElementById("tabBatch").classList.add("active");
    document.getElementById("viewBatch").style.display = "flex";
  } else if (tabName === "gallery") {
    document.getElementById("tabGallery").classList.add("active");
    document.getElementById("viewGallery").style.display = "flex";
    loadGallery();
  }
}

// 3. Xử lý giao diện chọn lựa chọn cấu hình
function initSelectionControls() {
  // Model selection
  document.querySelectorAll("#modelSelection .radio-card").forEach(card => {
    card.addEventListener("click", () => {
      document.querySelectorAll("#modelSelection .radio-card").forEach(c => c.classList.remove("selected"));
      card.classList.add("selected");
      const radio = card.querySelector("input[type='radio']");
      if (radio) radio.checked = true;
    });
  });

  // Color Mode selection
  document.querySelectorAll("#colorModeSelection .color-mode-card").forEach(card => {
    card.addEventListener("click", () => {
      document.querySelectorAll("#colorModeSelection .color-mode-card").forEach(c => c.classList.remove("selected"));
      card.classList.add("selected");
      const radio = card.querySelector("input[type='radio']");
      if (radio) radio.checked = true;
    });
  });

  // Target Resolution buttons
  document.querySelectorAll(".res-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".res-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      selectedTargetRes = btn.getAttribute("data-res");
      updatePredictedTargetRes();
    });
  });
}

// 4. Kéo & Thả tập tin ảnh
function initDragDrop() {
  const dropZone = document.getElementById("dropZone");
  if (!dropZone) return;

  ["dragenter", "dragover"].forEach(event => {
    dropZone.addEventListener(event, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach(event => {
    dropZone.addEventListener(event, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.remove("dragover");
    });
  });

  dropZone.addEventListener("drop", (e) => {
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      loadImageFile(e.dataTransfer.files[0]);
    }
  });
}

function handleFileSelected(event) {
  if (event.target.files && event.target.files.length > 0) {
    loadImageFile(event.target.files[0]);
  }
}

function loadImageFile(file) {
  if (!file.type.startsWith("image/")) {
    alert("Vui lòng chỉ chọn tệp hình ảnh!");
    return;
  }

  currentFile = file;
  const reader = new FileReader();

  reader.onload = (e) => {
    const dataUrl = e.target.result;
    const tempImg = new Image();
    tempImg.onload = () => {
      currentImageMeta = {
        width: tempImg.naturalWidth,
        height: tempImg.naturalHeight,
        name: file.name
      };

      // Hiển thị Studio so sánh
      document.getElementById("dropZone").style.display = "none";
      document.getElementById("compareStudio").style.display = "flex";

      const imgOrig = document.getElementById("imgOriginal");
      const imgUpscaled = document.getElementById("imgUpscaled");

      imgOrig.src = dataUrl;
      imgUpscaled.src = dataUrl; // Ban đầu hiển thị ảnh gốc để sẵn sàng

      document.getElementById("metaFilename").textContent = file.name;
      document.getElementById("metaOriginalRes").textContent = `${tempImg.naturalWidth} × ${tempImg.naturalHeight}`;
      
      updatePredictedTargetRes();

      // Kích hoạt nút bấm
      document.getElementById("btnStartUpscale").disabled = false;
      document.getElementById("metricsHud").style.display = "none";
      document.getElementById("btnDownload").style.display = "none";

      // Reset zoom về 1x vừa khung
      resetZoom();

      // Đặt thanh trượt ở vị trí 50%
      setSliderPosition(50);
    };
    tempImg.src = dataUrl;
  };

  reader.readAsDataURL(file);
}

function updatePredictedTargetRes() {
  if (!currentImageMeta.width) return;
  const w = currentImageMeta.width;
  const h = currentImageMeta.height;
  let targetW = 3840;
  let targetH = 2160;

  if (selectedTargetRes === "8k") {
    if (w >= h) {
      targetW = 7680;
      targetH = Math.round(h * (7680 / w));
    } else {
      targetH = 7680;
      targetW = Math.round(w * (7680 / h));
    }
    document.getElementById("metaTargetRes").textContent = `${targetW} × ${targetH} (Siêu Nét 8K UHD)`;
  } else if (selectedTargetRes === "4k") {
    if (w >= h) {
      targetW = 3840;
      targetH = Math.round(h * (3840 / w));
    } else {
      targetH = 3840;
      targetW = Math.round(w * (3840 / h));
    }
    document.getElementById("metaTargetRes").textContent = `${targetW} × ${targetH} (Chuẩn 4K)`;
  } else if (selectedTargetRes === "2k") {
    if (w >= h) {
      targetW = 2560;
      targetH = Math.round(h * (2560 / w));
    } else {
      targetH = 2560;
      targetW = Math.round(w * (2560 / h));
    }
    document.getElementById("metaTargetRes").textContent = `${targetW} × ${targetH} (Chuẩn 2K)`;
  } else if (selectedTargetRes === "8x") {
    document.getElementById("metaTargetRes").textContent = `${w * 8} × ${h * 8} (Scale 8X)`;
  } else if (selectedTargetRes === "4x") {
    document.getElementById("metaTargetRes").textContent = `${w * 4} × ${h * 4} (Scale 4X)`;
  } else if (selectedTargetRes === "2x") {
    document.getElementById("metaTargetRes").textContent = `${w * 2} × ${h * 2} (Scale 2X)`;
  }
}

function resetWorkspace() {
  currentFile = null;
  currentImageMeta = { width: 0, height: 0, name: "" };
  document.getElementById("fileInput").value = "";
  document.getElementById("compareStudio").style.display = "none";
  document.getElementById("dropZone").style.display = "flex";
  document.getElementById("btnStartUpscale").disabled = true;
  resetZoom();
}

// 5. Điều khiển Phóng To / Thu Nhỏ (Zoom & Pan)
function adjustZoom(delta) {
  let target = Math.round((currentZoom + delta) * 100) / 100;
  setZoom(target);
}

function setPresetZoom(val) {
  setZoom(val);
}

function resetZoom() {
  currentPanX = 0;
  currentPanY = 0;
  setZoom(1.0);
}

function setZoom(val) {
  currentZoom = Math.max(1.0, Math.min(5.0, val));
  if (currentZoom <= 1.0) {
    currentZoom = 1.0;
    currentPanX = 0;
    currentPanY = 0;
  }

  const display = document.getElementById("zoomLevelDisplay");
  if (display) {
    display.textContent = `${Math.round(currentZoom * 100)}%`;
  }

  // Cập nhật trạng thái active của các nút pill preset
  document.querySelectorAll(".zoom-btn-pill").forEach(btn => {
    btn.classList.remove("active");
    const text = btn.textContent.trim();
    if (currentZoom === 1.0 && text === "1x") btn.classList.add("active");
    if (Math.abs(currentZoom - 2.0) < 0.05 && text === "2x") btn.classList.add("active");
    if (Math.abs(currentZoom - 3.5) < 0.05 && text === "3.5x") btn.classList.add("active");
  });

  const container = document.getElementById("comparisonContainer");
  if (container) {
    if (currentZoom > 1.0) {
      container.classList.add("is-zoomed");
    } else {
      container.classList.remove("is-zoomed");
    }
  }

  updateZoomTransform();
}

function updateZoomTransform() {
  const container = document.getElementById("comparisonContainer");
  const imgOriginal = document.getElementById("imgOriginal");
  const imgUpscaled = document.getElementById("imgUpscaled");

  if (!container || !imgOriginal || !imgUpscaled) return;

  if (currentZoom > 1.0) {
    const maxPanX = (container.clientWidth * (currentZoom - 1)) / 2;
    const maxPanY = (container.clientHeight * (currentZoom - 1)) / 2;
    currentPanX = Math.max(-maxPanX, Math.min(maxPanX, currentPanX));
    currentPanY = Math.max(-maxPanY, Math.min(maxPanY, currentPanY));
  } else {
    currentPanX = 0;
    currentPanY = 0;
  }

  const transformStyle = `translate(${currentPanX}px, ${currentPanY}px) scale(${currentZoom})`;
  imgOriginal.style.transform = transformStyle;
  imgUpscaled.style.transform = transformStyle;
}

// 6. Điều khiển thanh trượt Split Slider & Kéo Pan ảnh
function initSliderInteractions() {
  const container = document.getElementById("comparisonContainer");
  const divider = document.getElementById("sliderDivider");

  const moveSlider = (clientX) => {
    const rect = container.getBoundingClientRect();
    let posX = clientX - rect.left;
    if (posX < 0) posX = 0;
    if (posX > rect.width) posX = rect.width;
    const percentage = (posX / rect.width) * 100;
    setSliderPosition(percentage);
  };

  // Kéo thanh trượt
  divider.addEventListener("mousedown", (e) => {
    isDraggingSlider = true;
    e.stopPropagation();
    e.preventDefault();
  });

  divider.addEventListener("touchstart", (e) => {
    isDraggingSlider = true;
    e.stopPropagation();
  }, { passive: false });

  // Bắt đầu kéo Pan ảnh trên container khi Zoom > 1.0
  container.addEventListener("mousedown", (e) => {
    if (e.target.closest("#sliderDivider") || e.target.closest("#processingOverlay")) return;
    if (currentZoom > 1.0) {
      isPanning = true;
      hasDraggedWhilePanning = false;
      panStartX = e.clientX - currentPanX;
      panStartY = e.clientY - currentPanY;
      container.classList.add("is-panning");
      e.preventDefault();
    }
  });

  window.addEventListener("mousemove", (e) => {
    if (isDraggingSlider) {
      moveSlider(e.clientX);
    } else if (isPanning && currentZoom > 1.0) {
      hasDraggedWhilePanning = true;
      currentPanX = e.clientX - panStartX;
      currentPanY = e.clientY - panStartY;
      updateZoomTransform();
    }
  });

  window.addEventListener("mouseup", () => {
    isDraggingSlider = false;
    if (isPanning) {
      isPanning = false;
      container.classList.remove("is-panning");
    }
  });

  // Cuộn chuột để Phóng to / Thu nhỏ trực tiếp (Mouse Wheel)
  container.addEventListener("wheel", (e) => {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.25 : -0.25;
    adjustZoom(delta);
  }, { passive: false });

  // Touch Support cho cả slider và Pan
  container.addEventListener("touchstart", (e) => {
    if (e.target.closest("#sliderDivider") || e.target.closest("#processingOverlay")) return;
    if (currentZoom > 1.0 && e.touches.length === 1) {
      isPanning = true;
      panStartX = e.touches[0].clientX - currentPanX;
      panStartY = e.touches[0].clientY - currentPanY;
      container.classList.add("is-panning");
    }
  }, { passive: true });

  window.addEventListener("touchmove", (e) => {
    if (isDraggingSlider && e.touches.length > 0) {
      moveSlider(e.touches[0].clientX);
      e.preventDefault();
    } else if (isPanning && currentZoom > 1.0 && e.touches.length > 0) {
      currentPanX = e.touches[0].clientX - panStartX;
      currentPanY = e.touches[0].clientY - panStartY;
      updateZoomTransform();
      e.preventDefault();
    }
  }, { passive: false });

  window.addEventListener("touchend", () => {
    isDraggingSlider = false;
    if (isPanning) {
      isPanning = false;
      container.classList.remove("is-panning");
    }
  });

  // Nhấp chuột bất kỳ đâu trên container để di chuyển thanh trượt tới đó (khi zoom 1x)
  container.addEventListener("click", (e) => {
    if (e.target.closest("#sliderDivider") || e.target.closest("#processingOverlay")) return;
    if (hasDraggedWhilePanning) return;
    if (currentZoom === 1.0) {
      moveSlider(e.clientX);
    }
  });

  // Đảm bảo ảnh ở layer trên luôn có chiều rộng bằng container
  window.addEventListener("resize", syncImageDimensions);
}

function syncImageDimensions() {
  const container = document.getElementById("comparisonContainer");
  const imgUpscaled = document.getElementById("imgUpscaled");
  if (container && imgUpscaled) {
    imgUpscaled.style.width = `${container.clientWidth}px`;
    imgUpscaled.style.height = `${container.clientHeight}px`;
  }
}

function setSliderPosition(percentage) {
  const clamped = Math.max(0, Math.min(100, percentage));
  const divider = document.getElementById("sliderDivider");
  const wrapper = document.getElementById("upscaledWrapper");
  if (divider && wrapper) {
    divider.style.left = `${clamped}%`;
    wrapper.style.width = `${clamped}%`;
  }
  syncImageDimensions();
}

// 6. Gửi lệnh Nâng Cấp Ảnh Đơn qua API
async function startSingleUpscale() {
  if (!currentFile) return;

  const btnStart = document.getElementById("btnStartUpscale");
  const overlay = document.getElementById("processingOverlay");
  const processingText = document.getElementById("processingText");
  const processingSub = document.getElementById("processingSub");

  btnStart.disabled = true;
  overlay.style.display = "flex";

  const selectedModel = document.querySelector("input[name='model']:checked")?.value || "realesrgan-x4plus";
  const selectedColor = document.querySelector("input[name='color_mode']:checked")?.value || "ycbcr";
  const outputFormat = document.getElementById("outputFormat").value || "png";

  processingText.textContent = "AI đang phân giải chi tiết 4K...";
  if (selectedColor === "ycbcr") {
    processingSub.textContent = "Thuật toán YCbCr đang khóa tuyệt đối màu sắc gốc";
  } else if (selectedColor === "lab") {
    processingSub.textContent = "Đang cân bằng sắc thái LAB Reinhard";
  } else {
    processingSub.textContent = "Mạng nơ-ron đang xử lý chi tiết điểm ảnh";
  }

  const chkGlass = document.getElementById("chkGlassMode");
  const glassMode = chkGlass ? chkGlass.checked : true;

  if (glassMode) {
    processingSub.textContent = "Đang tối ưu độ khúc xạ thủy tinh & thanh lọc ánh lóa specular";
  }

  const clientSessionId = "sess_" + Math.random().toString(36).substring(2, 10);
  const progressBar = document.getElementById("progressBarFill");
  const progressPercent = document.getElementById("progressPercent");

  if (progressBar) progressBar.style.width = "0%";
  if (progressPercent) progressPercent.textContent = "Đang khởi tạo AI... 0%";

  const formData = new FormData();
  formData.append("file", currentFile);
  formData.append("model_key", selectedModel);
  formData.append("target_mode", selectedTargetRes);
  formData.append("color_mode", selectedColor);
  formData.append("output_format", outputFormat);
  formData.append("tile_size", "256");
  formData.append("glass_mode", glassMode ? "true" : "false");
  formData.append("client_session_id", clientSessionId);

  // Polling tiến độ từng mảnh tile mỗi 400ms
  const pollTimer = setInterval(async () => {
    try {
      const pRes = await fetch(`/api/progress/${clientSessionId}`);
      if (pRes.ok) {
        const pData = await pRes.json();
        if (pData.total > 0) {
          const pct = Math.min(100, Math.max(0, pData.pct || 0));
          if (progressBar) progressBar.style.width = `${pct}%`;
          if (progressPercent) {
            if (pData.current > 0) {
              progressPercent.textContent = `Đang xử lý mảnh ${pData.current}/${pData.total} (${pct}%)`;
            } else {
              progressPercent.textContent = `Đang nạp mô hình vào GPU...`;
            }
          }
        }
      }
    } catch (_) {}
  }, 400);

  try {
    const response = await fetch("/api/upscale", {
      method: "POST",
      body: formData
    });

    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || "Xử lý thất bại");
    }

    const data = await response.json();

    if (progressBar) progressBar.style.width = "100%";
    if (progressPercent) progressPercent.textContent = "Hoàn tất 100%!";

    // Cập nhật ảnh kết quả vào layer Upscaled
    const imgUpscaled = document.getElementById("imgUpscaled");
    imgUpscaled.src = data.output_url + `?t=${Date.now()}`;

    // Cập nhật HUD Metrics
    document.getElementById("metricsHud").style.display = "grid";
    document.getElementById("hudResolution").textContent = `${data.output_size[0]} × ${data.output_size[1]}`;
    
    const colorPct = data.color_stats?.fidelity_percentage || 100;
    document.getElementById("hudColorFidelity").textContent = `${colorPct}% (Zero Color Drift)`;
    document.getElementById("hudTime").textContent = `${data.elapsed_seconds}s`;
    document.getElementById("hudFileSize").textContent = `${data.output_filesize_mb} MB`;

    // Cập nhật nút Download
    const btnDownload = document.getElementById("btnDownload");
    const outFilename = data.output_filename || (data.download_url ? data.download_url.split("/").pop() : "image_4k.png");
    btnDownload.href = data.download_url;
    btnDownload.setAttribute("data-download-url", data.download_url);
    btnDownload.setAttribute("data-filename", outFilename);
    btnDownload.style.display = "inline-flex";

    // Mở trượt giữa 50% để tiện so sánh
    setSliderPosition(50);

  } catch (error) {
    alert("Có lỗi xảy ra trong quá trình nâng cấp: " + error.message);
  } finally {
    clearInterval(pollTimer);
    overlay.style.display = "none";
    btnStart.disabled = false;
  }
}

// 7. Xử lý Hàng Loạt (Batch)
function handleBatchSelected(e) {
  if (!e.target.files || e.target.files.length === 0) return;
  batchFilesQueue = Array.from(e.target.files);
  renderBatchGrid();
  document.getElementById("btnStartBatch").disabled = batchFilesQueue.length === 0;
}

function renderBatchGrid() {
  const grid = document.getElementById("batchGrid");
  grid.innerHTML = "";

  batchFilesQueue.forEach((file, idx) => {
    const card = document.createElement("div");
    card.className = "gallery-card";
    card.innerHTML = `
      <div style="height: 140px; display: flex; align-items: center; justify-content: center; background: rgba(0,0,0,0.4); font-size: 13px; color: var(--text-dim);">
        ${file.name}
      </div>
      <div class="gallery-card-body">
        <div>
          <div class="gallery-title">${file.name}</div>
          <div class="gallery-date">${(file.size / 1024 / 1024).toFixed(2)} MB</div>
        </div>
        <span class="pill" id="batchStatus-${idx}">Đang chờ</span>
      </div>
    `;
    grid.appendChild(card);
  });
}

async function startBatchProcessing() {
  if (batchFilesQueue.length === 0) return;
  const btnStart = document.getElementById("btnStartBatch");
  btnStart.disabled = true;

  const selectedModel = document.querySelector("input[name='model']:checked")?.value || "realesrgan-x4plus";
  const selectedColor = document.querySelector("input[name='color_mode']:checked")?.value || "ycbcr";

  for (let i = 0; i < batchFilesQueue.length; i++) {
    const file = batchFilesQueue[i];
    const statusEl = document.getElementById(`batchStatus-${i}`);
    if (statusEl) {
      statusEl.textContent = "Đang xử lý...";
      statusEl.style.color = "var(--primary)";
    }

    const formData = new FormData();
    formData.append("file", file);
    formData.append("model_key", selectedModel);
    formData.append("target_mode", selectedTargetRes);
    formData.append("color_mode", selectedColor);

    try {
      const res = await fetch("/api/upscale", { method: "POST", body: formData });
      if (res.ok) {
        if (statusEl) {
          statusEl.textContent = "Hoàn thành 4K ✓";
          statusEl.style.color = "var(--accent-emerald)";
        }
      } else {
        if (statusEl) {
          statusEl.textContent = "Lỗi";
          statusEl.style.color = "#ef4444";
        }
      }
    } catch (e) {
      if (statusEl) statusEl.textContent = "Lỗi kết nối";
    }
  }

  btnStart.disabled = false;
  alert("Đã hoàn tất xử lý danh sách ảnh hàng loạt! Bạn có thể vào tab Lịch Sử Xuất Ảnh để tải về.");
}

// 8. Tải danh sách Gallery Lịch Sử
async function loadGallery() {
  const grid = document.getElementById("galleryGrid");
  grid.innerHTML = "<div class='empty-state'>Đang tải danh sách ảnh 4K...</div>";

  try {
    const res = await fetch("/api/history");
    const data = await res.json();

    if (!data.history || data.history.length === 0) {
      grid.innerHTML = "<div class='empty-state'>Chưa có ảnh 4K nào được tạo. Hãy nâng cấp ảnh đầu tiên!</div>";
      return;
    }

    grid.innerHTML = "";
    data.history.forEach(item => {
      const card = document.createElement("div");
      card.className = "gallery-card";
      card.innerHTML = `
        <a href="${item.url}" target="_blank">
          <img class="gallery-thumb" src="${item.url}" alt="${item.filename}" loading="lazy">
        </a>
        <div class="gallery-card-body">
          <div>
            <div class="gallery-title" title="${item.filename}">${item.filename}</div>
            <div class="gallery-date">${item.created_at} • ${item.size_mb} MB</div>
          </div>
          <a class="btn-download" href="${item.download_url}" download="${item.filename}" style="padding: 6px 12px; font-size: 11px;">
            Tải Về
          </a>
        </div>
      `;
      grid.appendChild(card);
    });
  } catch (err) {
    grid.innerHTML = "<div class='empty-state'>Không thể tải lịch sử ảnh.</div>";
  }
}

// 9. Xử lý Tải ảnh về ổ cứng & Sao chép đường dẫn thư mục outputs
function handleDownloadClick(event) {
  const btn = (event && event.currentTarget) ? event.currentTarget : document.getElementById("btnDownload");
  if (!btn) return;

  const url = btn.getAttribute("data-download-url") || btn.href;
  const filename = btn.getAttribute("data-filename") || (url ? url.split("/").pop() : "ai_upscaled_4k.png");
  if (!url || url === "#") return;

  btn.setAttribute("download", filename);
  btn.download = filename;

  // Kích hoạt điều hướng tải file gốc trực tiếp
  window.location.assign(url);
}

function copyOutputsFolderPath() {
  const path = "D:\\Project\\Upgrade4k\\outputs";
  const btnText = document.getElementById("copyPathText");
  const origText = btnText ? btnText.textContent : "Mở Thư Mục Ảnh";

  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(path).then(() => {
      if (btnText) btnText.textContent = "✓ Đã Chép outputs!";
      alert("ĐÃ SAO CHÉP ĐƯỜNG DẪN Ổ CỨNG!\n\nToàn bộ ảnh 4K được AI lưu sẵn trên máy tính của bạn tại:\n" + path + "\n\n👉 Cách xem ảnh nhanh:\n1. Nhấn tổ hợp phím Win + R trên bàn phím\n2. Nhấn Ctrl + V để dán đường dẫn\n3. Bấm Enter để mở ngay thư mục ảnh 4K!");
      setTimeout(() => {
        if (btnText) btnText.textContent = origText;
      }, 3000);
    }).catch(() => {
      prompt("Toàn bộ ảnh 4K được lưu trực tiếp trên máy tính tại:", path);
    });
  } else {
    prompt("Toàn bộ ảnh 4K được lưu trực tiếp trên máy tính tại:", path);
  }
}
