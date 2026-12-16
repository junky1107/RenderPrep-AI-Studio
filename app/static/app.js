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
  initCropDownsizeControls();
  initOutputFolderState();
  if (typeof initInpaintStudio === "function") {
    initInpaintStudio();
  }
  // Support direct ?tab=... and ?mode=... query params (useful for deep links & guide previews)
  try {
    const params = new URLSearchParams(window.location.search);
    const reqLang = params.get("lang");
    if ((reqLang === "en" || reqLang === "vi") && typeof setAppLanguage === "function") {
      setAppLanguage(reqLang);
    }
    const reqTab = params.get("tab");
    if (reqTab) {
      switchTab(reqTab);
      const reqSub = params.get("sub");
      if (reqTab === "single" && reqSub === "batch") switchUpscaleSubMode("batch");
      if (reqTab === "inpaint" && reqSub === "batch" && typeof switchInpaintSubMode === "function") switchInpaintSubMode("batch");
    }
  } catch (_) {}
});

let serverRuntimePaths = {
  base_dir: "",
  outputs_dir: "",
  inputs_dir: "",
  sample_dir: ""
};

// 1. Khởi tạo & Kiểm tra thông tin phần cứng và theo dõi quá trình nạp tài nguyên
async function initHardwareInfo() {
  const overlay = document.getElementById("startupLoadingOverlay");
  const statusMsgEl = document.getElementById("startupStatusMsg");
  const progressBar = document.getElementById("startupProgressBar");
  const hwStatusEl = document.getElementById("hardwareStatus");

  let isReady = false;
  let attempts = 0;
  let progressPct = 25;

  while (!isReady && attempts < 90) {
    attempts++;
    try {
      const res = await fetch("/api/info");
      if (res.ok) {
        const data = await res.json();

        if (data.paths) {
          serverRuntimePaths = data.paths;
          if (!localStorage.getItem("upgrade4k_output_dir") && data.paths.outputs_dir) {
            activeOutputDir = data.paths.outputs_dir;
            updateOutputDirDisplays();
          }
        }

        if (data.ready) {
          isReady = true;
          if (hwStatusEl && data.hardware) {
            hwStatusEl.textContent = data.hardware.status || "Hệ thống sẵn sàng";
          }
          if (statusMsgEl) {
            statusMsgEl.textContent = "Hệ thống AI đã nạp hoàn tất! Đang mở Studio...";
          }
          if (progressBar) {
            progressBar.style.width = "100%";
          }
          // Chờ hiệu ứng mượt rồi ẩn overlay
          setTimeout(() => {
            if (overlay) {
              overlay.classList.add("hidden");
              setTimeout(() => { overlay.style.display = "none"; }, 600);
            }
          }, 450);
          return;
        } else {
          // Chưa sẵn sàng (AI đang nạp)
          if (statusMsgEl && data.status_msg) {
            statusMsgEl.textContent = data.status_msg;
          }
          progressPct = Math.min(92, progressPct + 4);
          if (progressBar) {
            progressBar.style.width = `${progressPct}%`;
          }
        }
      }
    } catch (err) {
      // Server đang khởi động
      if (statusMsgEl) {
        statusMsgEl.textContent = (typeof getAppLanguage === "function" && getAppLanguage() === "vi")
          ? "Đang khởi động máy chủ Studio cục bộ..."
          : "Starting local Studio engine...";
      }
    }
    await new Promise(r => setTimeout(r, 600));
  }

  // Quá thời gian hoặc lỗi
  if (overlay) {
    overlay.classList.add("hidden");
    setTimeout(() => { overlay.style.display = "none"; }, 600);
  }
}

// 2. Chuyển đổi tab điều hướng (6 tab gọn gàng)
function switchTab(tabName) {
  if (tabName === "batch") {
    switchTab("single");
    switchUpscaleSubMode("batch");
    return;
  }
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
  const viewIds = ["viewSingle", "viewCropDownsize", "viewInpaint", "viewConvertRename", "viewMaterial3D", "viewGallery"];
  viewIds.forEach(id => {
    const el = document.getElementById(id);
    if (el) el.style.display = "none";
  });

  if (tabName === "single") {
    document.getElementById("tabSingle").classList.add("active");
    document.getElementById("viewSingle").style.display = "grid";
  } else if (tabName === "crop-downsize") {
    document.getElementById("tabCropDownsize").classList.add("active");
    document.getElementById("viewCropDownsize").style.display = "flex";
    switchCropSubMode(currentCropSubMode || "single");
  } else if (tabName === "inpaint") {
    document.getElementById("tabInpaint").classList.add("active");
    document.getElementById("viewInpaint").style.display = "flex";
    if (typeof onInpaintTabActivated === "function") {
      onInpaintTabActivated();
    }
  } else if (tabName === "convert-rename") {
    const tabBtn = document.getElementById("tabConvertRename");
    const viewEl = document.getElementById("viewConvertRename");
    if (tabBtn) tabBtn.classList.add("active");
    if (viewEl) viewEl.style.display = "grid";
    if (typeof onConvertRenameTabActivated === "function") {
      onConvertRenameTabActivated();
    }
  } else if (tabName === "material-3d") {
    document.getElementById("tabMaterial3D").classList.add("active");
    document.getElementById("viewMaterial3D").style.display = "flex";
    setTimeout(() => {
      initMat3DScene();
    }, 50);
  } else if (tabName === "gallery") {
    document.getElementById("tabGallery").classList.add("active");
    document.getElementById("viewGallery").style.display = "flex";
    loadGallery();
  }
}

let currentUpscaleSubMode = "single";
function switchUpscaleSubMode(mode) {
  currentUpscaleSubMode = mode === "batch" ? "batch" : "single";
  const isBatch = currentUpscaleSubMode === "batch";

  const btnS = document.getElementById("btnUpscaleModeSingle");
  const btnB = document.getElementById("btnUpscaleModeBatch");
  if (btnS) { btnS.classList.toggle("active", !isBatch); btnS.setAttribute("aria-pressed", String(!isBatch)); }
  if (btnB) { btnB.classList.toggle("active", isBatch); btnB.setAttribute("aria-pressed", String(isBatch)); }

  const singlePane = document.getElementById("upscaleSinglePane");
  const batchPane = document.getElementById("upscaleBatchPane");
  if (singlePane) singlePane.style.display = isBatch ? "none" : "flex";
  if (batchPane) batchPane.style.display = isBatch ? "flex" : "none";

  const btnRunSingle = document.getElementById("btnStartUpscale");
  const btnRunBatch = document.getElementById("btnStartBatch");
  if (btnRunSingle) btnRunSingle.style.display = isBatch ? "none" : "flex";
  if (btnRunBatch) btnRunBatch.style.display = isBatch ? "flex" : "none";
}

function openUserGuide() {
  const lang = (typeof getAppLanguage === "function") ? getAppLanguage() : "en";
  fetch(`/api/open-guide?lang=${encodeURIComponent(lang)}`, { method: "POST" })
    .then(res => {
      if (!res.ok) throw new Error("fallback");
    })
    .catch(() => {
      window.open(`/static/guide/index.html?lang=${encodeURIComponent(lang)}`, "_blank", "noopener");
    });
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

  // Upscale Output Naming Rule toggle
  const upNamingSel = document.getElementById("upscaleNamingMode");
  const upSuffixRow = document.getElementById("upscaleSuffixRow");
  const syncUpNaming = () => {
    if (upNamingSel && upSuffixRow) {
      upSuffixRow.style.display = upNamingSel.value === "suffix" ? "flex" : "none";
    }
  };
  if (upNamingSel) {
    upNamingSel.addEventListener("change", syncUpNaming);
    syncUpNaming();
  }

  // Drag & Drop (files or folders) on Upscale Batch pane
  const upBatchPane = document.getElementById("upscaleBatchPane");
  if (upBatchPane) {
    ["dragenter", "dragover"].forEach(ev => {
      upBatchPane.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        upBatchPane.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach(ev => {
      upBatchPane.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        upBatchPane.classList.remove("dragover");
      });
    });
    upBatchPane.addEventListener("drop", async (e) => {
      if (!e.dataTransfer) return;
      if (window.StudioBatchHelpers) {
        const entries = await window.StudioBatchHelpers.extractDroppedImageEntries(e.dataTransfer);
        if (entries.length > 0) loadUpscaleBatchEntries(entries);
      } else if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
        handleBatchSelected({ target: { files: e.dataTransfer.files } });
      }
    });
  }

  window.addEventListener("renderprep:langchange", () => {
    renderBatchProgressBox();
    if (batchQueueItems.length > 0) renderBatchGrid();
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

  const _trUp = (en, vi) => (typeof window.getAppLanguage === "function" && window.getAppLanguage() === "vi") ? vi : en;

  if (glassMode) {
    processingSub.textContent = _trUp(
      "Enhancing glass refraction & specular highlights",
      "Đang tối ưu độ khúc xạ thủy tinh & thanh lọc ánh lóa specular"
    );
  }

  const clientSessionId = "sess_" + Math.random().toString(36).substring(2, 10);
  const progressBar = document.getElementById("progressBarFill");
  const progressPercent = document.getElementById("progressPercent");

  if (progressBar) progressBar.style.width = "0%";
  if (progressPercent) progressPercent.textContent = _trUp("Initializing AI... 0%", "Đang khởi tạo AI... 0%");

  const namingMode = document.getElementById("upscaleNamingMode")?.value || "keep";
  const outputSuffix = document.getElementById("upscaleOutputSuffix")?.value || "_4k";

  const formData = new FormData();
  formData.append("file", currentFile);
  formData.append("model_key", selectedModel);
  formData.append("target_mode", selectedTargetRes);
  formData.append("color_mode", selectedColor);
  formData.append("output_format", outputFormat);
  formData.append("tile_size", "256");
  formData.append("glass_mode", glassMode ? "true" : "false");
  formData.append("naming_mode", namingMode);
  formData.append("output_suffix", outputSuffix);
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
            if (pData.step === "saving") {
              progressPercent.textContent = _trUp(`Saving output (${pct}%)...`, `Đang lưu tệp (${pct}%)...`);
            } else if (pData.current > 0) {
              progressPercent.textContent = _trUp(
                `Upscaling tile ${pData.current}/${pData.total} (${pct}%)`,
                `Đang xử lý mảnh ${pData.current}/${pData.total} (${pct}%)`
              );
            } else {
              progressPercent.textContent = _trUp("Loading model onto GPU...", "Đang nạp mô hình vào GPU...");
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

// 7. Xử lý Hàng Loạt (Batch AI Upscale) — hỗ trợ thư mục & thanh tiến trình chi tiết
let batchQueueItems = []; // { file, relDir, relPath, status, stepEn, stepVi, result, error }
let upscaleBatchProgressState = null;
let upscaleBatchBusy = false;
let upscaleBatchStopRequested = false;

function _trBatch(en, vi) {
  return (typeof window.getAppLanguage === "function" && window.getAppLanguage() === "vi") ? vi : en;
}

function _escBatchHtml(s) {
  return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function loadUpscaleBatchEntries(entries) {
  const valid = (entries || []).filter(it => it && it.file);
  if (valid.length === 0) return;
  batchQueueItems = valid.map(it => ({
    file: it.file,
    relDir: it.relDir || "",
    relPath: it.relPath || it.file.name,
    status: "pending",
    stepEn: "",
    stepVi: "",
    result: null,
    error: null
  }));
  batchFilesQueue = batchQueueItems.map(it => it.file);
  upscaleBatchProgressState = null;
  renderBatchProgressBox();
  renderBatchGrid();
  const btnStart = document.getElementById("btnStartBatch");
  if (btnStart) btnStart.disabled = batchQueueItems.length === 0;
}

function handleBatchSelected(e) {
  if (!e.target.files || e.target.files.length === 0) return;
  const entries = window.StudioBatchHelpers
    ? window.StudioBatchHelpers.normalizeFileListEntries(e.target.files)
    : Array.from(e.target.files).map(f => ({ file: f, relDir: "", relPath: f.name }));
  loadUpscaleBatchEntries(entries);
  if (e.target && "value" in e.target) e.target.value = "";
}

function clearUpscaleBatchQueue() {
  if (upscaleBatchBusy) return;
  batchQueueItems = [];
  batchFilesQueue = [];
  upscaleBatchProgressState = null;
  renderBatchProgressBox();
  renderBatchGrid();
  const btnStart = document.getElementById("btnStartBatch");
  if (btnStart) btnStart.disabled = true;
}

function stopUpscaleBatch() {
  if (!upscaleBatchBusy) return;
  upscaleBatchStopRequested = true;
  renderBatchProgressBox();
}

function renderBatchProgressBox() {
  const box = document.getElementById("upscaleBatchProgressBox");
  if (!box) return;
  const p = upscaleBatchProgressState;
  if (!p) {
    box.style.display = "none";
    return;
  }
  box.style.display = "flex";
  const titleEl = document.getElementById("upscaleBatchProgressTitle");
  const countEl = document.getElementById("upscaleBatchProgressCount");
  const barEl = document.getElementById("upscaleBatchProgressBar");
  const stepEl = document.getElementById("upscaleBatchProgressStep");
  const stopBtn = document.getElementById("btnStopUpscaleBatch");

  const pct = Math.max(0, Math.min(100, Math.round(p.pct || 0)));
  if (titleEl) titleEl.textContent = _trBatch(p.titleEn, p.titleVi);
  if (countEl) countEl.textContent = `${p.completed}/${p.total} (${pct}%)`;
  if (barEl) {
    barEl.max = 100;
    barEl.value = pct;
  }
  if (stepEl) stepEl.textContent = _trBatch(p.stepEn, p.stepVi);
  if (stopBtn) {
    stopBtn.style.display = p.active ? "inline-flex" : "none";
    stopBtn.disabled = Boolean(upscaleBatchStopRequested);
    stopBtn.textContent = upscaleBatchStopRequested
      ? _trBatch("Stopping...", "Đang dừng...")
      : _trBatch("⏹ Stop", "⏹ Dừng");
  }
  box.classList.toggle("is-done", Boolean(p.finished && !p.hasError));
  box.classList.toggle("is-error", Boolean(p.hasError));
}

function renderBatchGrid() {
  const grid = document.getElementById("batchGrid");
  if (!grid) return;
  if (batchQueueItems.length === 0) {
    grid.innerHTML = `<div class="empty-state">${_trBatch(
      "No images queued yet. Select images, select a folder, or drag & drop a folder here.",
      "Chưa có ảnh nào trong hàng đợi. Hãy chọn ảnh, chọn thư mục, hoặc kéo thả thư mục vào đây."
    )}</div>`;
    return;
  }
  grid.innerHTML = "";

  batchQueueItems.forEach((item, idx) => {
    const file = item.file;
    const card = document.createElement("div");
    card.className = `gallery-card batch-status-${item.status}`;
    const folderTag = item.relDir
      ? `<div class="batch-folder-chip" title="outputs/${_escBatchHtml(item.relDir)}">📁 ${_escBatchHtml(item.relDir)}</div>`
      : "";

    let statusBadge = `<span class="pill" id="batchStatus-${idx}">${_trBatch("⏳ Queued", "⏳ Đang chờ")}</span>`;
    let previewHtml = `
      <div style="height: 120px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; background: rgba(0,0,0,0.35); padding: 10px; font-size: 12px; color: var(--text-dim); text-align: center;">
        ${folderTag}
        <span style="word-break: break-all;">${_escBatchHtml(file.name)}</span>
      </div>`;

    if (item.status === "running") {
      const txt = _trBatch(item.stepEn || "Processing...", item.stepVi || "Đang xử lý...");
      statusBadge = `<span class="pill" id="batchStatus-${idx}" style="color: var(--primary); border-color: rgba(6,182,212,0.45);">⚙️ ${_escBatchHtml(txt)}</span>`;
    } else if (item.status === "done" && item.result) {
      const r = item.result;
      previewHtml = `<img class="gallery-thumb" src="${r.output_url}?t=${Date.now()}" alt="${_escBatchHtml(r.output_filename)}" style="height: 120px; width: 100%; object-fit: cover; cursor: pointer;" onclick="openLightbox('${r.output_url}')">`;
      statusBadge = `<a class="pill" href="${r.download_url}" download="${_escBatchHtml(r.output_filename)}" style="color: var(--accent-emerald); border-color: rgba(16,185,129,0.45); text-decoration: none;">✓ ${r.elapsed_seconds}s • ⬇️</a>`;
    } else if (item.status === "error") {
      statusBadge = `<span class="pill" id="batchStatus-${idx}" style="color: #ef4444; border-color: rgba(239,68,68,0.45);" title="${_escBatchHtml(item.error)}">✕ ${_trBatch("Error", "Lỗi")}</span>`;
    } else if (item.status === "stopped") {
      statusBadge = `<span class="pill" id="batchStatus-${idx}">${_trBatch("⏹ Stopped", "⏹ Đã dừng")}</span>`;
    }

    const displayName = (item.status === "done" && item.result) ? item.result.output_filename : file.name;
    card.innerHTML = `
      ${previewHtml}
      <div class="gallery-card-body">
        <div style="min-width: 0;">
          <div class="gallery-title" title="${_escBatchHtml(item.relPath || file.name)}">${_escBatchHtml(displayName)}</div>
          <div class="gallery-date">${(file.size / 1024 / 1024).toFixed(2)} MB${item.relDir ? ` • ${_escBatchHtml(item.relDir)}` : ""}</div>
        </div>
        ${statusBadge}
      </div>
    `;
    grid.appendChild(card);
  });
}

async function startBatchProcessing() {
  if (batchQueueItems.length === 0 || upscaleBatchBusy) return;
  const btnStart = document.getElementById("btnStartBatch");
  upscaleBatchBusy = true;
  upscaleBatchStopRequested = false;
  if (btnStart) btnStart.disabled = true;

  const selectedModel = document.querySelector("input[name='model']:checked")?.value || "realesrgan-x4plus";
  const selectedColor = document.querySelector("input[name='color_mode']:checked")?.value || "ycbcr";
  const outputFormat = document.getElementById("outputFormat")?.value || "png";
  const glassMode = document.getElementById("chkGlassEnhancement")?.checked ?? true;
  const namingMode = document.getElementById("upscaleNamingMode")?.value || "keep";
  const outputSuffix = document.getElementById("upscaleOutputSuffix")?.value || "_4k";

  const total = batchQueueItems.length;
  const startTime = performance.now();
  let okCount = 0;
  let errCount = 0;

  batchQueueItems.forEach(it => {
    it.status = "pending";
    it.stepEn = "";
    it.stepVi = "";
    it.result = null;
    it.error = null;
  });
  renderBatchGrid();

  const folderLbl = window.StudioBatchHelpers
    ? window.StudioBatchHelpers.summarizeFolderLabel(batchQueueItems)
    : "";

  const setProgress = (patch) => {
    upscaleBatchProgressState = Object.assign(
      {
        active: true,
        completed: okCount,
        total,
        pct: 0,
        titleEn: `Batch AI Upscale (${selectedTargetRes.toUpperCase()})`,
        titleVi: `Nâng Cấp AI Hàng Loạt (${selectedTargetRes.toUpperCase()})`,
        stepEn: "",
        stepVi: "",
        finished: false,
        hasError: false,
      },
      upscaleBatchProgressState || {},
      patch
    );
    renderBatchProgressBox();
  };

  for (let i = 0; i < total; i++) {
    if (upscaleBatchStopRequested) {
      for (let j = i; j < total; j++) batchQueueItems[j].status = "stopped";
      break;
    }

    const item = batchQueueItems[i];
    const sessionId = `upb_${Date.now().toString(36)}_${i}_${Math.random().toString(36).slice(2, 6)}`;
    item.status = "running";
    item.stepEn = "Initializing...";
    item.stepVi = "Đang khởi tạo...";
    renderBatchGrid();

    const basePct = (i / total) * 100;
    const span = 100 / total;
    setProgress({
      completed: i,
      pct: basePct + span * 0.05,
      stepEn: `Image ${i + 1}/${total} (${item.file.name}) — Initializing AI...`,
      stepVi: `Ảnh ${i + 1}/${total} (${item.file.name}) — Đang khởi tạo AI...`,
    });

    const pollTimer = setInterval(async () => {
      try {
        const pRes = await fetch(`/api/progress/${sessionId}`);
        if (!pRes.ok) return;
        const pData = await pRes.json();
        const frac = Math.max(0, Math.min(1, (pData.pct || 0) / 100));
        let sEn = "Upscaling...";
        let sVi = "Đang nâng cấp...";
        if (pData.step === "saving") {
          sEn = "Saving output file...";
          sVi = "Đang lưu tệp đầu ra...";
        } else if (pData.current > 0 && pData.total > 0) {
          sEn = `Upscaling tile ${pData.current}/${pData.total}`;
          sVi = `Nâng cấp mảnh ${pData.current}/${pData.total}`;
        }
        item.stepEn = sEn;
        item.stepVi = sVi;
        const stEl = document.getElementById(`batchStatus-${i}`);
        if (stEl) stEl.textContent = `⚙️ ${_trBatch(sEn, sVi)}`;
        setProgress({
          completed: i,
          pct: basePct + span * frac,
          stepEn: `Image ${i + 1}/${total} (${item.file.name}) — ${sEn}`,
          stepVi: `Ảnh ${i + 1}/${total} (${item.file.name}) — ${sVi}`,
        });
      } catch (_) {}
    }, 450);

    const formData = new FormData();
    formData.append("file", item.file);
    formData.append("model_key", selectedModel);
    formData.append("target_mode", selectedTargetRes);
    formData.append("color_mode", selectedColor);
    formData.append("output_format", outputFormat);
    formData.append("glass_mode", glassMode ? "true" : "false");
    formData.append("naming_mode", namingMode);
    formData.append("output_suffix", outputSuffix);
    formData.append("rel_dir", item.relDir || "");
    formData.append("client_session_id", sessionId);

    try {
      const res = await fetch("/api/upscale", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upscale failed");
      item.status = "done";
      item.result = data;
      okCount++;
    } catch (e) {
      item.status = "error";
      item.error = e.message || String(e);
      errCount++;
    } finally {
      clearInterval(pollTimer);
    }

    renderBatchGrid();
    setProgress({ completed: i + 1, pct: ((i + 1) / total) * 100 });
  }

  const elapsed = ((performance.now() - startTime) / 1000).toFixed(1);
  const outDest = folderLbl ? `outputs/${folderLbl}/` : "outputs/";
  if (upscaleBatchStopRequested) {
    setProgress({
      active: false,
      finished: true,
      hasError: errCount > 0,
      completed: okCount + errCount,
      stepEn: `⏹ Stopped: ${okCount}/${total} completed in ${elapsed}s (Errors: ${errCount}) → ${outDest}`,
      stepVi: `⏹ Đã dừng: hoàn tất ${okCount}/${total} ảnh trong ${elapsed}s (Lỗi: ${errCount}) → ${outDest}`,
    });
  } else {
    setProgress({
      active: false,
      finished: true,
      hasError: errCount > 0,
      completed: total,
      pct: 100,
      stepEn: `✓ Completed ${okCount}/${total} images in ${elapsed}s (Errors: ${errCount}) → Saved to ${outDest}`,
      stepVi: `✓ Hoàn tất ${okCount}/${total} ảnh trong ${elapsed}s (Lỗi: ${errCount}) → Đã lưu tại ${outDest}`,
    });
  }

  upscaleBatchBusy = false;
  upscaleBatchStopRequested = false;
  if (btnStart) btnStart.disabled = false;
  renderBatchProgressBox();
  if (typeof window.showAppToast === "function") {
    window.showAppToast(
      _trBatch(`Upscaled ${okCount}/${total} images in ${elapsed}s!`, `Đã nâng cấp xong ${okCount}/${total} ảnh (${elapsed}s)!`),
      errCount > 0 ? "warning" : "success"
    );
  }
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

let toastTimer = null;
function showToast(message) {
  const toast = document.getElementById("appToast");
  if (!toast) return;
  toast.textContent = message;
  toast.style.display = "flex";
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toast.style.display = "none";
  }, 3500);
}

let activeOutputDir = "";

async function initOutputFolderState() {
  const saved = localStorage.getItem("upgrade4k_output_dir");
  try {
    const res = await fetch("/api/output-folder");
    const data = await res.json();
    const normalizePath = (value) => (value || "").replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
    const savedBase = localStorage.getItem("upgrade4k_output_base");
    const sameInstall = savedBase && data.base_dir && normalizePath(savedBase) === normalizePath(data.base_dir);
    if (saved && saved.trim() && sameInstall) {
      const fd = new FormData();
      fd.append("folder_path", saved.trim());
      const restore = await fetch("/api/set-output-folder", { method: "POST", body: fd });
      const restored = await restore.json();
      activeOutputDir = restored.success && restored.output_dir ? restored.output_dir : data.current;
    } else {
      localStorage.removeItem("upgrade4k_output_dir");
      activeOutputDir = data && data.current ? data.current : "";
    }
    if (data && data.base_dir) localStorage.setItem("upgrade4k_output_base", data.base_dir);
  } catch (e) {
    activeOutputDir = serverRuntimePaths.outputs_dir || "outputs";
  }
  updateOutputDirDisplays();
}

function updateOutputDirDisplays() {
  const inp = document.getElementById("customOutputDirInput");
  if (inp && inp.value !== activeOutputDir) inp.value = activeOutputDir;

  const headerBadge = document.getElementById("globalOutputFolderDisplay");
  if (headerBadge) headerBadge.textContent = activeOutputDir;

  const hudCrop = document.getElementById("hudCropSavePath");
  if (hudCrop) hudCrop.textContent = activeOutputDir;

  const bannerPath = document.getElementById("batchCompleteBannerPath");
  if (bannerPath) bannerPath.textContent = activeOutputDir;
}

async function handleOutputFolderInputChange(newPath) {
  const clean = (newPath || "").trim();
  try {
    const fd = new FormData();
    fd.append("folder_path", clean);
    const res = await fetch("/api/set-output-folder", { method: "POST", body: fd });
    const data = await res.json();
    if (data.success && data.output_dir) {
      activeOutputDir = data.output_dir;
      localStorage.setItem("upgrade4k_output_dir", activeOutputDir);
      if (data.base_dir || serverRuntimePaths.base_dir) {
        localStorage.setItem("upgrade4k_output_base", data.base_dir || serverRuntimePaths.base_dir);
      }
      updateOutputDirDisplays();
      showToast("✓ Đã đổi thư mục lưu sang: " + activeOutputDir);
    } else {
      showToast("⚠️ Lỗi đổi thư mục: " + (data.error || "Không hợp lệ"));
    }
  } catch (err) {
    showToast("⚠️ Lỗi kết nối máy chủ");
  }
}

function handleBrowserOutputFolderSelected(event) {
  if (!event.target.files || event.target.files.length === 0) return;
  const sampleRel = event.target.files[0].webkitRelativePath || "";
  const folderName = sampleRel.split("/")[0] || "";
  const suggested = activeOutputDir || folderName;
  const userChoice = prompt(
    `Trình duyệt đã chọn thư mục: "${folderName}"\nDo cơ chế bảo mật của trình duyệt web không lấy trực tiếp ký tự ổ đĩa (D:\\, C:\\), vui lòng xác nhận hoặc sửa đường dẫn đầy đủ:`,
    suggested
  );
  if (userChoice && userChoice.trim()) {
    handleOutputFolderInputChange(userChoice.trim());
  }
}

async function resetOutputFolderToDefault() {
  try {
    const fd = new FormData();
    fd.append("folder_path", "");
    const res = await fetch("/api/set-output-folder", { method: "POST", body: fd });
    const data = await res.json();
    if (data.success && data.output_dir) {
      activeOutputDir = data.output_dir;
      localStorage.removeItem("upgrade4k_output_dir");
      updateOutputDirDisplays();
      showToast("✓ Đã đưa về thư mục lưu mặc định: " + activeOutputDir);
    }
  } catch (e) {
    showToast("⚠️ Lỗi khi đặt lại thư mục mặc định");
  }
}

function promptChangeGlobalOutputDir() {
  const newPath = prompt("Nhập đường dẫn thư mục lưu ảnh đầu ra trên máy tính:", activeOutputDir);
  if (newPath !== null && newPath.trim() !== "") {
    handleOutputFolderInputChange(newPath.trim());
  }
}

async function openOutputsFolder(customPath = null) {
  const target = customPath || activeOutputDir || serverRuntimePaths.outputs_dir || "outputs";
  showToast("📂 Đang mở File Explorer: " + target);
  try {
    const fd = new FormData();
    fd.append("folder_path", target);
    const res = await fetch("/api/open-outputs", {
      method: "POST",
      body: fd
    });
    const data = await res.json();
    if (data.success) {
      showToast("✓ Đã mở thư mục trên File Explorer: " + (data.path || target));
      return;
    }
  } catch (e) {
    console.warn("Lỗi gọi /api/open-outputs:", e);
  }
  // Fallback nếu có lỗi
  copyOutputsFolderPathFallback(target);
}

function copyOutputsFolderPathFallback(targetPath = null) {
  const path = targetPath || activeOutputDir || serverRuntimePaths.outputs_dir || "outputs";
  const btnText = document.getElementById("copyPathText");
  const origText = btnText ? btnText.textContent : "Mở Thư Mục outputs";

  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(path).then(() => {
      showToast("✓ Đã sao chép đường dẫn: " + path);
      if (btnText) btnText.textContent = "✓ Đã Chép đường dẫn!";
      setTimeout(() => {
        if (btnText) btnText.textContent = origText;
      }, 3000);
    }).catch(() => {
      prompt("Toàn bộ ảnh được lưu trực tiếp trên máy tính tại:", path);
    });
  } else {
    prompt("Toàn bộ ảnh được lưu trực tiếp trên máy tính tại:", path);
  }
}

function copyOutputsFolderPath() {
  openOutputsFolder();
}

// ==========================================================================
// 10. Logic Xử Lý Crop & Downsize (Compact & Batch Folder Studio)
// ==========================================================================
let cropSelectedFiles = []; // Danh sách File được chọn/thả trực tiếp
let cropSelectedFile = null;  // Tham chiếu tương thích đến ảnh đầu tiên
let currentCropMultiResults = [];
let currentCropMultiActiveIndex = 0;
let currentCropSubMode = "single"; // "single" or "folder"
let selectedCropMode = "center_square";
let selectedDownsizePreset = "sample_q8";
let selectedNamingMode = "five_digits"; // "five_digits" (default) or "keep_original"

// Folder batch state
let folderBatchSource = null; // "local" or "browser"
let folderBatchLocalPath = "";
let folderBatchBrowserFiles = [];
let folderBatchScannedItems = [];
let folderBatchSubfolders = [];
let activeSubfolderFilter = "ALL";

function cleanBaseStemJS(filename) {
  let stem = filename.replace(/\.[^/.]+$/, "");
  const suffixes = [
    "-fullresolution", "-fullsize", "-origin", "-original",
    "_fullresolution", "_fullsize", "_origin", "_original",
    "-downsize", "_downsize",
    "-crop", "_crop",
    "-full", "_full"
  ];
  let changed = true;
  while (changed) {
    changed = false;
    const lower = stem.toLowerCase();
    for (const s of suffixes) {
      if (lower.endsWith(s)) {
        stem = stem.substring(0, stem.length - s.length);
        changed = true;
        break;
      }
    }
  }
  return stem.replace(/^[-_]+|[-_]+$/g, "") || "image";
}

function computeNamingStemsJS(filename, namingMode = selectedNamingMode) {
  const stem = filename.replace(/\.[^/.]+$/, "");
  const cleaned = cleanBaseStemJS(filename);
  let base = "";
  if (namingMode === "five_digits") {
    const match = stem.match(/(\d{5})/);
    if (match) {
      base = `${match[1]}-bitmap`;
    } else {
      const allDigits = (stem.match(/\d/g) || []).join("");
      if (allDigits.length >= 5) {
        base = `${allDigits.substring(0, 5)}-bitmap`;
      } else if (allDigits.length > 0) {
        base = `${allDigits}-bitmap`;
      } else {
        base = cleaned.endsWith("-bitmap") ? cleaned : `${cleaned}-bitmap`;
      }
    }
  } else {
    base = cleaned;
  }
  const extMatch = filename.match(/\.[^/.]+$/);
  const origExt = extMatch ? extMatch[0].toLowerCase() : ".jpg";
  return {
    base: base,
    fullres: `${base}-fullresolution${origExt}`,
    crop: `${base}-crop.jpg`,
    downsize: `${base}-downsize.jpg`
  };
}

function switchCropSubMode(mode) {
  currentCropSubMode = mode;
  document.getElementById("btnSubModeSingle").classList.toggle("active", mode === "single");
  document.getElementById("btnSubModeFolder").classList.toggle("active", mode === "folder");

  document.getElementById("subViewSingle").style.display = mode === "single" ? "flex" : "none";
  document.getElementById("subViewFolder").style.display = mode === "folder" ? "flex" : "none";

  const mainBtn = document.getElementById("btnStartCropDown");
  if (mainBtn) {
    if (mode === "single") {
      mainBtn.style.display = "flex";
      mainBtn.disabled = !cropSelectedFiles || cropSelectedFiles.length === 0;
      const countLabel = cropSelectedFiles && cropSelectedFiles.length > 1 ? ` (${cropSelectedFiles.length} ẢNH)` : (cropSelectedFiles && cropSelectedFiles.length === 1 ? " (1 ẢNH)" : "");
      mainBtn.innerHTML = `
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
        BẮT ĐẦU CROP & DOWNSIZE${countLabel}
      `;
      mainBtn.onclick = startCropDownsize;
    } else {
      mainBtn.style.display = "flex";
      mainBtn.disabled = folderBatchScannedItems.length === 0;
      mainBtn.innerHTML = `
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
        XỬ LÝ FOLDER (${folderBatchScannedItems.length} ẢNH)
      `;
      mainBtn.onclick = startProcessingFolderBatch;
    }
  }
}

function initCropDownsizeControls() {
  // Compact Tile: Crop Mode
  document.querySelectorAll("#cropModeSelection .compact-tile").forEach(tile => {
    tile.addEventListener("click", () => {
      document.querySelectorAll("#cropModeSelection .compact-tile").forEach(t => t.classList.remove("active"));
      tile.classList.add("active");
      selectedCropMode = tile.getAttribute("data-crop") || "center_square";
    });
  });

  // Compact Chip: Downsize Preset
  document.querySelectorAll("#downsizePresetSelection .compact-chip").forEach(chip => {
    chip.addEventListener("click", () => {
      document.querySelectorAll("#downsizePresetSelection .compact-chip").forEach(c => c.classList.remove("active"));
      chip.classList.add("active");
      selectedDownsizePreset = chip.getAttribute("data-preset") || "sample_q8";
    });
  });

  // Naming Mode Selection Cards
  document.querySelectorAll("#namingRuleSelection .naming-card").forEach(card => {
    card.addEventListener("click", () => {
      document.querySelectorAll("#namingRuleSelection .naming-card").forEach(c => c.classList.remove("active"));
      card.classList.add("active");
      const radio = card.querySelector("input[type='radio']");
      if (radio) radio.checked = true;
      selectedNamingMode = card.getAttribute("data-naming") || "five_digits";

      // Update dest-rule label
      const destRuleEl = document.getElementById("destRuleLabel");
      if (destRuleEl) {
        if (selectedNamingMode === "five_digits") {
          destRuleEl.innerHTML = `Tên file: <code>&lt;5-số&gt;-bitmap-fullres / crop / downsize</code>`;
        } else {
          destRuleEl.innerHTML = `Tên file: <code>&lt;tên-gốc&gt;-fullres / crop / downsize</code>`;
        }
      }

      // Re-render Explorer preview if folder items already scanned
      if (folderBatchScannedItems && folderBatchScannedItems.length > 0) {
        renderFolderScanSummary(folderBatchLocalPath || "Thư mục đã chọn", folderBatchScannedItems);
      }
      // Re-render Multi queue items if selected
      if (cropSelectedFiles && cropSelectedFiles.length > 1) {
        renderCropSelectionState();
      }
    });
  });

  // Drag & drop for Single / Multi direct mode
  const dropZoneCrop = document.getElementById("dropZoneCrop");
  if (dropZoneCrop) {
    ["dragenter", "dragover"].forEach(event => {
      dropZoneCrop.addEventListener(event, (e) => {
        e.preventDefault();
        e.stopPropagation();
        dropZoneCrop.classList.add("dragover");
      });
    });

    ["dragleave", "drop"].forEach(event => {
      dropZoneCrop.addEventListener(event, (e) => {
        e.preventDefault();
        e.stopPropagation();
        dropZoneCrop.classList.remove("dragover");
      });
    });

    dropZoneCrop.addEventListener("drop", (e) => {
      const files = Array.from(e.dataTransfer.files).filter(f => f.type.startsWith("image/") || /\.(jpe?g|png|webp|bmp)$/i.test(f.name));
      if (files.length > 0) {
        addCropSelectedFiles(files);
      }
    });
  }

  // Drag & drop for adding more files in queue card
  const queueAddMore = document.getElementById("cropQueueAddMoreDropzone");
  if (queueAddMore) {
    ["dragenter", "dragover"].forEach(event => {
      queueAddMore.addEventListener(event, (e) => {
        e.preventDefault();
        e.stopPropagation();
        queueAddMore.style.borderColor = "#10b981";
        queueAddMore.style.background = "rgba(16, 185, 129, 0.15)";
      });
    });

    ["dragleave", "drop"].forEach(event => {
      queueAddMore.addEventListener(event, (e) => {
        e.preventDefault();
        e.stopPropagation();
        queueAddMore.style.borderColor = "";
        queueAddMore.style.background = "";
      });
    });

    queueAddMore.addEventListener("drop", (e) => {
      const files = Array.from(e.dataTransfer.files).filter(f => f.type.startsWith("image/") || /\.(jpe?g|png|webp|bmp)$/i.test(f.name));
      if (files.length > 0) {
        addCropSelectedFiles(files);
      }
    });
  }
}

// =================== SINGLE & MULTI DIRECT MODE LOGIC ===================
function handleCropFileSelected(event) {
  const files = Array.from(event.target.files).filter(f => f.type.startsWith("image/") || /\.(jpe?g|png|webp|bmp)$/i.test(f.name));
  if (files.length > 0) {
    addCropSelectedFiles(files);
  }
  event.target.value = "";
}

function addCropSelectedFiles(newFiles) {
  if (!newFiles || newFiles.length === 0) return;

  newFiles.forEach(f => {
    const exists = cropSelectedFiles.some(existing => existing.name === f.name && existing.size === f.size);
    if (!exists) {
      cropSelectedFiles.push(f);
    }
  });

  cropSelectedFile = cropSelectedFiles[0] || null;
  renderCropSelectionState();
}

function removeCropFileAt(index) {
  if (index >= 0 && index < cropSelectedFiles.length) {
    cropSelectedFiles.splice(index, 1);
  }
  cropSelectedFile = cropSelectedFiles[0] || null;
  if (cropSelectedFiles.length === 0) {
    resetCropWorkspace();
  } else {
    renderCropSelectionState();
  }
}

function renderCropSelectionState() {
  const dropZone = document.getElementById("dropZoneCrop");
  const queueCard = document.getElementById("cropMultiQueueCard");
  const studio = document.getElementById("cropResultStudio");
  const btn = document.getElementById("btnStartCropDown");

  if (studio) studio.style.display = "none";

  if (cropSelectedFiles.length === 0) {
    resetCropWorkspace();
    return;
  }

  if (cropSelectedFiles.length === 1) {
    if (dropZone) dropZone.style.display = "block";
    if (queueCard) queueCard.style.display = "none";
    if (btn && currentCropSubMode === "single") {
      btn.disabled = false;
      btn.innerHTML = `
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
        BẮT ĐẦU CROP & DOWNSIZE (1 ẢNH)
      `;
    }
    const f = cropSelectedFiles[0];
    const title = document.querySelector("#dropZoneCrop .drop-title");
    if (title) title.innerHTML = `Đã chọn: <span style="color:#10b981;">${f.name}</span> (${(f.size / 1024 / 1024).toFixed(1)} MB)`;
    const sub = document.querySelector("#dropZoneCrop .drop-subtitle");
    if (sub) sub.innerHTML = `Bấm nút <strong>"BẮT ĐẦU CROP & DOWNSIZE"</strong> bên trái để xuất 3 file! (Hoặc kéo thả thêm ảnh vào)`;
  } else {
    // Multiple files selected
    if (dropZone) dropZone.style.display = "none";
    if (queueCard) queueCard.style.display = "block";
    if (btn && currentCropSubMode === "single") {
      btn.disabled = false;
      btn.innerHTML = `
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
        BẮT ĐẦU CROP & DOWNSIZE (${cropSelectedFiles.length} ẢNH)
      `;
    }

    const badge = document.getElementById("cropQueueBadgeCount");
    if (badge) badge.textContent = `${cropSelectedFiles.length} Ảnh`;

    const totalMb = cropSelectedFiles.reduce((acc, cur) => acc + cur.size, 0) / (1024 * 1024);
    const title = document.getElementById("cropQueueTitle");
    if (title) title.textContent = `Đã chọn ${cropSelectedFiles.length} ảnh (${totalMb.toFixed(1)} MB)`;

    const sub = document.getElementById("cropQueueSub");
    if (sub) sub.textContent = `Sẵn sàng chuyển đổi thành ${cropSelectedFiles.length * 3} file chuẩn quy cách (Fullres, Crop, Downsize)`;

    const list = document.getElementById("cropQueueFilesList");
    if (list) {
      list.innerHTML = "";
      cropSelectedFiles.forEach((file, idx) => {
        const item = document.createElement("div");
        item.className = "queue-file-item";
        const thumbUrl = URL.createObjectURL(file);
        const stems = computeNamingStemsJS(file.name, selectedNamingMode);
        item.innerHTML = `
          <img src="${thumbUrl}" class="queue-file-thumb" alt="thumb">
          <div class="queue-file-details">
            <span class="queue-file-name" title="${file.name}">${file.name}</span>
            <div class="queue-file-meta">
              <span>${(file.size / 1024 / 1024).toFixed(1)} MB</span>
              <span>•</span>
              <span class="preview-stem" title="${stems.base}">${stems.base}</span>
            </div>
          </div>
          <button type="button" class="queue-file-remove-btn" onclick="removeCropFileAt(${idx})" title="Bỏ ảnh này">×</button>
        `;
        list.appendChild(item);
      });
    }
  }
}

async function startCropDownsize() {
  if (!cropSelectedFiles || cropSelectedFiles.length === 0) return;

  const overlay = document.getElementById("cropProcessingOverlay");
  const dropZone = document.getElementById("dropZoneCrop");
  const queueCard = document.getElementById("cropMultiQueueCard");
  const studio = document.getElementById("cropResultStudio");
  const btn = document.getElementById("btnStartCropDown");
  const procTrack = document.getElementById("cropProcessingTrack");
  const procFill = document.getElementById("cropProcessingFill");
  const procText = document.getElementById("cropProcessingText");
  const procSub = document.getElementById("cropProcessingSubtext");

  if (overlay) overlay.style.display = "flex";
  if (dropZone) dropZone.style.display = "none";
  if (queueCard) queueCard.style.display = "none";
  if (studio) studio.style.display = "none";
  if (btn) btn.disabled = true;

  if (cropSelectedFiles.length === 1) {
    if (procTrack) procTrack.style.display = "none";
    if (procSub) procSub.textContent = "";
    if (procText) procText.textContent = "Đang xử lý Crop & Downsize...";

    const formData = new FormData();
    formData.append("file", cropSelectedFiles[0]);
    formData.append("crop_mode", selectedCropMode);
    formData.append("downsize_preset", selectedDownsizePreset);
    formData.append("naming_mode", selectedNamingMode);
    if (activeOutputDir) formData.append("custom_output_dir", activeOutputDir);

    try {
      const res = await fetch("/api/crop-downsize", { method: "POST", body: formData });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || "Lỗi xử lý");
      }
      const data = await res.json();
      renderCropSingleResult(data);
    } catch (err) {
      alert("Có lỗi xảy ra khi xử lý: " + err.message);
      if (overlay) overlay.style.display = "none";
      renderCropSelectionState();
      if (btn) btn.disabled = false;
    }
  } else {
    // Multi files sequential processing with real-time progress
    if (procTrack) procTrack.style.display = "block";
    const total = cropSelectedFiles.length;
    const multiResults = [];
    const errors = [];

    for (let i = 0; i < total; i++) {
      const file = cropSelectedFiles[i];
      const percent = Math.round((i / total) * 100);
      if (procFill) procFill.style.width = `${percent}%`;
      if (procText) procText.textContent = `Đang xử lý ảnh ${i + 1} / ${total}... (${percent}%)`;
      if (procSub) procSub.textContent = file.name;

      const formData = new FormData();
      formData.append("file", file);
      formData.append("crop_mode", selectedCropMode);
      formData.append("downsize_preset", selectedDownsizePreset);
      formData.append("naming_mode", selectedNamingMode);
      if (activeOutputDir) formData.append("custom_output_dir", activeOutputDir);

      try {
        const res = await fetch("/api/crop-downsize", { method: "POST", body: formData });
        if (!res.ok) {
          const err = await res.json();
          errors.push({ filename: file.name, error: err.detail || "Lỗi server" });
        } else {
          const data = await res.json();
          multiResults.push(data);
        }
      } catch (err) {
        errors.push({ filename: file.name, error: err.message });
      }
    }

    if (procFill) procFill.style.width = "100%";
    if (procText) procText.textContent = `Đã hoàn tất xử lý ${multiResults.length} / ${total} ảnh!`;

    if (multiResults.length === 0) {
      alert("Không có ảnh nào xử lý thành công:\n" + errors.map(e => `${e.filename}: ${e.error}`).join("\n"));
      if (overlay) overlay.style.display = "none";
      renderCropSelectionState();
      if (btn) btn.disabled = false;
      return;
    }

    setTimeout(() => {
      renderCropMultiResults(multiResults);
    }, 400);
  }
}

function updateCropCardsWithData(data) {
  // Metadata toolbar
  document.getElementById("cropMetaFilename").textContent = data.original_filename;
  document.getElementById("cropMetaOriginalRes").textContent = `${data.original_resolution[0]} × ${data.original_resolution[1]}`;

  // Card 1: Fullresolution Output
  if (data.fullresolution) {
    document.getElementById("cardFullresFilename").textContent = data.fullresolution.filename;
    document.getElementById("cardFullresRes").textContent = data.fullresolution.resolution_label + " px";
    document.getElementById("cardFullresSize").textContent = data.fullresolution.filesize_mb + " MB";
    const fullresImg = document.getElementById("cardFullresImg");
    fullresImg.src = data.fullresolution.url + "?t=" + Date.now();
    const btnDownFullres = document.getElementById("btnDownloadCardFullres");
    btnDownFullres.href = data.fullresolution.download_url;
    btnDownFullres.download = data.fullresolution.filename;
  }

  // Card 2: Crop
  document.getElementById("cardCropFilename").textContent = data.crop.filename;
  document.getElementById("cardCropRes").textContent = data.crop.resolution_label + " px";
  document.getElementById("cardCropSize").textContent = data.crop.filesize_mb + " MB";
  const modeLabels = {
    "original_ratio": "100% Tỉ Lệ Gốc (W:H)",
    "center_square": "Vuông 1:1 Tâm",
    "top_square": "Vuông Đỉnh (Top)",
    "bottom_square": "Vuông Đáy (Bottom)",
    "aspect_16_9": "Khung 16:9",
    "aspect_4_3": "Khung 4:3 / 3:2"
  };
  const cropPill = document.getElementById("cardCropModePill");
  if (cropPill) {
    cropPill.textContent = modeLabels[data.crop.mode] || "Vuông 1:1 Tâm";
  }
  const cropImg = document.getElementById("cardCropImg");
  cropImg.src = data.crop.url + "?t=" + Date.now();
  const btnDownCrop = document.getElementById("btnDownloadCardCrop");
  btnDownCrop.href = data.crop.download_url;
  btnDownCrop.download = data.crop.filename;

  // Card 3: Downsize
  document.getElementById("cardDownFilename").textContent = data.downsize.filename;
  document.getElementById("cardDownRes").textContent = data.downsize.resolution_label + " px (100% Nguyên Bản)";
  document.getElementById("cardDownSize").textContent = `${data.downsize.filesize_mb} MB (Giảm ~40%)`;
  const downImg = document.getElementById("cardDownImg");
  downImg.src = data.downsize.url + "?t=" + Date.now();
  const btnDownDown = document.getElementById("btnDownloadCardDown");
  btnDownDown.href = data.downsize.download_url;
  btnDownDown.download = data.downsize.filename;

  // HUD Metrics
  document.getElementById("hudCropOrigRes").textContent = `${data.downsize.resolution_label} (Không đổi)`;
  document.getElementById("hudCropTime").textContent = `${data.elapsed_seconds || 0.1}s`;
  const hudNamingMode = document.getElementById("hudNamingModeVal");
  if (hudNamingMode) {
    hudNamingMode.textContent = selectedNamingMode === "five_digits" ? "Rút gọn 5 số (ID-bitmap)" : "Giữ nguyên tên gốc";
  }
}

function renderCropSingleResult(data) {
  const overlay = document.getElementById("cropProcessingOverlay");
  const studio = document.getElementById("cropResultStudio");
  const btn = document.getElementById("btnStartCropDown");

  if (overlay) overlay.style.display = "none";
  if (studio) studio.style.display = "block";
  if (btn) btn.disabled = false;

  const selectorBar = document.getElementById("cropBatchSelectorBar");
  if (selectorBar) selectorBar.style.display = "none";

  const statusTag = document.getElementById("cropMetaStatusTag");
  if (statusTag) statusTag.textContent = "Xuất Đủ 3 File Hoàn Tất ✓";

  const btnZip = document.getElementById("btnCropDownloadZip");
  const btnZipLabel = document.getElementById("btnCropDownloadZipLabel");
  if (btnZip && data.zip) {
    btnZip.href = data.zip.download_url;
    btnZip.download = data.zip.filename;
    btnZip.onclick = null;
    if (btnZipLabel) btnZipLabel.textContent = "Tải Trọn Bộ ZIP (3 File)";
  }

  updateCropCardsWithData(data);
}

function renderCropMultiResults(results) {
  const overlay = document.getElementById("cropProcessingOverlay");
  const studio = document.getElementById("cropResultStudio");
  const btn = document.getElementById("btnStartCropDown");

  if (overlay) overlay.style.display = "none";
  if (studio) studio.style.display = "block";
  if (btn) btn.disabled = false;

  if (!results || results.length === 0) {
    alert("Không có ảnh nào được xử lý thành công.");
    resetCropWorkspace();
    return;
  }

  if (results.length === 1) {
    renderCropSingleResult(results[0]);
    return;
  }

  currentCropMultiResults = results;
  currentCropMultiActiveIndex = 0;

  const selectorBar = document.getElementById("cropBatchSelectorBar");
  if (selectorBar) selectorBar.style.display = "block";

  const statusTag = document.getElementById("cropMetaStatusTag");
  if (statusTag) statusTag.textContent = `Hoàn Tất Cả ${results.length} Ảnh (${results.length * 3} File) ✓`;

  // Render selector chips
  const chipsContainer = document.getElementById("cropBatchSelectorChips");
  if (chipsContainer) {
    chipsContainer.innerHTML = "";
    results.forEach((r, idx) => {
      const chip = document.createElement("div");
      chip.className = `selector-chip-item ${idx === 0 ? "active" : ""}`;
      chip.id = `selectorChip_${idx}`;
      const thumbUrl = r.crop ? r.crop.url : (r.fullresolution ? r.fullresolution.url : '');
      chip.innerHTML = `
        <img src="${thumbUrl}" class="selector-chip-thumb" alt="thumb">
        <span class="selector-chip-name">${formatTruncatedName(r.original_filename, 20)}</span>
        <span class="selector-chip-badge">3 file</span>
      `;
      chip.onclick = () => selectCropMultiActiveIndex(idx);
      chipsContainer.appendChild(chip);
    });
  }

  // Master ZIP button
  const btnZip = document.getElementById("btnCropDownloadZip");
  const btnZipLabel = document.getElementById("btnCropDownloadZipLabel");
  if (btnZip) {
    btnZip.removeAttribute("href");
    btnZip.removeAttribute("download");
    btnZip.onclick = (e) => {
      e.preventDefault();
      downloadMultiResultsZip(results);
    };
    if (btnZipLabel) {
      btnZipLabel.textContent = `Tải Toàn Bộ ZIP (${results.length * 3} File)`;
    }
  }

  // Display first item
  selectCropMultiActiveIndex(0);
}

function selectCropMultiActiveIndex(index) {
  currentCropMultiActiveIndex = index;
  document.querySelectorAll(".selector-chip-item").forEach((c, i) => {
    c.classList.toggle("active", i === index);
  });
  const data = currentCropMultiResults[index];
  if (!data) return;
  updateCropCardsWithData(data);
}

async function downloadMultiResultsZip(results) {
  const allFiles = [];
  results.forEach(r => {
    if (r.fullresolution) allFiles.push(r.fullresolution.filename);
    if (r.crop) allFiles.push(r.crop.filename);
    if (r.downsize) allFiles.push(r.downsize.filename);
  });

  const btnZipLabel = document.getElementById("btnCropDownloadZipLabel");
  const oldText = btnZipLabel ? btnZipLabel.textContent : "";
  if (btnZipLabel) btnZipLabel.textContent = "Đang nén ZIP...";

  try {
    const res = await fetch("/api/crop-downsize/download-multi-zip", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        files: allFiles,
        custom_output_dir: activeOutputDir,
        filename: `batch_crop_downsize_${results.length}_anh.zip`
      })
    });

    if (!res.ok) {
      throw new Error("Không thể tạo file ZIP tổng hợp từ máy chủ.");
    }

    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `batch_crop_downsize_${results.length}_anh.zip`;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }, 2000);
  } catch (err) {
    alert("Lỗi tải ZIP: " + err.message);
  } finally {
    if (btnZipLabel) btnZipLabel.textContent = oldText;
  }
}

function resetCropWorkspace() {
  cropSelectedFiles = [];
  cropSelectedFile = null;
  currentCropMultiResults = [];
  currentCropMultiActiveIndex = 0;

  const dropZone = document.getElementById("dropZoneCrop");
  const queueCard = document.getElementById("cropMultiQueueCard");
  const studio = document.getElementById("cropResultStudio");
  const selectorBar = document.getElementById("cropBatchSelectorBar");
  const overlay = document.getElementById("cropProcessingOverlay");
  const btn = document.getElementById("btnStartCropDown");

  if (dropZone) dropZone.style.display = "block";
  if (queueCard) queueCard.style.display = "none";
  if (studio) studio.style.display = "none";
  if (selectorBar) selectorBar.style.display = "none";
  if (overlay) overlay.style.display = "none";

  if (btn && currentCropSubMode === "single") {
    btn.disabled = true;
    btn.innerHTML = `
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
      BẮT ĐẦU CROP & DOWNSIZE
    `;
  }

  const title = document.querySelector("#dropZoneCrop .drop-title");
  if (title) title.textContent = "Kéo & Thả Một Hoặc Nhiều Ảnh Vào Đây";
  const sub = document.querySelector("#dropZoneCrop .drop-subtitle");
  if (sub) sub.innerHTML = `hoặc <span class="highlight-link" style="color: #10b981;">nhấn để duyệt file ảnh từ máy tính (chọn được nhiều ảnh)</span>`;
}

async function loadSampleMelamine(event) {
  if (event) {
    event.preventDefault();
    event.stopPropagation();
  }
  try {
    const title = document.querySelector("#dropZoneCrop .drop-title");
    if (title) title.textContent = "Đang nạp file mẫu từ thư mục sample...";
    const sampleUrl = "/sample/MELAMINE%20S6/21334-bitmap-van-go-mdf-phu-melamine-s6-fullresolution.jpg";
    const res = await fetch(sampleUrl);
    if (!res.ok) throw new Error("Không thể tải ảnh mẫu từ /sample");
    const blob = await res.blob();
    const file = new File([blob], "21334-bitmap-van-go-mdf-phu-melamine-s6-fullresolution.jpg", { type: "image/jpeg" });
    addCropSelectedFiles([file]);
    startCropDownsize();
  } catch (err) {
    alert("Không thể nạp file mẫu tự động: " + err.message);
    resetCropWorkspace();
  }
}

// =================== FOLDER BATCH MODE LOGIC ===================
function setFolderPathSample() {
  const input = document.getElementById("inputLocalFolderPath");
  if (input) {
    input.value = serverRuntimePaths.sample_dir || "sample";
    scanLocalFolderAction();
  }
}

function setFolderPathInputs() {
  const input = document.getElementById("inputLocalFolderPath");
  if (input) {
    input.value = serverRuntimePaths.inputs_dir || "inputs";
    scanLocalFolderAction();
  }
}

async function scanLocalFolderAction() {
  const input = document.getElementById("inputLocalFolderPath");
  const folderPath = input ? input.value.trim() : "";
  if (!folderPath) {
    alert("Vui lòng nhập đường dẫn thư mục trên máy tính!");
    return;
  }

  const formData = new FormData();
  formData.append("folder_path", folderPath);
  formData.append("skip_existing", "false");

  try {
    const res = await fetch("/api/crop-downsize/scan-folder", {
      method: "POST",
      body: formData
    });
    const data = await res.json();
    if (!data.valid) {
      alert("Lỗi: " + (data.error || "Không thể quét thư mục"));
      return;
    }

    if (!data.files || data.files.length === 0) {
      alert(`Không tìm thấy ảnh nào trong: ${folderPath}`);
      return;
    }

    folderBatchSource = "local";
    folderBatchLocalPath = data.folder_path;
    folderBatchScannedItems = data.files;
    folderBatchSubfolders = data.folder_groups || [];
    activeSubfolderFilter = "ALL";

    renderFolderScanSummary(data.folder_path, data.files);
  } catch (err) {
    alert("Lỗi kết nối khi quét thư mục: " + err.message);
  }
}

function handleBrowserFolderSelected(event) {
  const rawFiles = Array.from(event.target.files);
  const supported = /\.(jpe?g|png|webp|bmp|tif|tiff)$/i;
  const validFiles = rawFiles.filter(f => supported.test(f.name));

  if (validFiles.length === 0) {
    alert("Không tìm thấy ảnh hợp lệ nào trong thư mục vừa chọn!");
    return;
  }

  folderBatchSource = "browser";
  folderBatchBrowserFiles = validFiles;

  // Tự động gom nhóm theo thư mục con
  const foldersDict = {};
  folderBatchScannedItems = validFiles.map(f => {
    let rel_dir = "";
    if (f.webkitRelativePath) {
      const parts = f.webkitRelativePath.split("/");
      rel_dir = parts.slice(1, -1).join("/");
    }
    const folder_display = rel_dir || "[Thư mục gốc]";
    const item = {
      name: f.name,
      rel_dir: rel_dir,
      folder_display: folder_display,
      size_mb: roundFileSizeMb(f.size),
      size_bytes: f.size,
      rawFile: f
    };
    if (!foldersDict[folder_display]) {
      foldersDict[folder_display] = {
        rel_dir: rel_dir,
        display_name: folder_display,
        count: 0,
        files: []
      };
    }
    foldersDict[folder_display].files.push(item);
    foldersDict[folder_display].count++;
    return item;
  });

  folderBatchSubfolders = Object.values(foldersDict);
  activeSubfolderFilter = "ALL";

  const folderName = validFiles[0].webkitRelativePath ? validFiles[0].webkitRelativePath.split("/")[0] : "Thư mục máy tính";
  renderFolderScanSummary(folderName, folderBatchScannedItems);
}

function setBrowserFolderFiles(files, folderLabel) {
  folderBatchSource = "browser";
  folderBatchBrowserFiles = files;

  const foldersDict = {};
  folderBatchScannedItems = files.map(f => {
    let rel_dir = "";
    if (f.webkitRelativePath) {
      const parts = f.webkitRelativePath.split("/");
      rel_dir = parts.slice(1, -1).join("/");
    }
    const folder_display = rel_dir || "[Thư mục gốc]";
    const item = {
      name: f.name,
      rel_dir: rel_dir,
      folder_display: folder_display,
      size_mb: roundFileSizeMb(f.size),
      size_bytes: f.size,
      rawFile: f
    };
    if (!foldersDict[folder_display]) {
      foldersDict[folder_display] = {
        rel_dir: rel_dir,
        display_name: folder_display,
        count: 0,
        files: []
      };
    }
    foldersDict[folder_display].files.push(item);
    foldersDict[folder_display].count++;
    return item;
  });

  folderBatchSubfolders = Object.values(foldersDict);
  activeSubfolderFilter = "ALL";

  renderFolderScanSummary(folderLabel, folderBatchScannedItems);
}

function roundFileSizeMb(bytes) {
  return +(bytes / (1024 * 1024)).toFixed(2);
}

let explorerCurrentViewMode = "grid";

function setExplorerViewMode(mode) {
  explorerCurrentViewMode = mode;
  const btnGrid = document.getElementById("btnViewModeGrid");
  const btnList = document.getElementById("btnViewModeList");
  const gridView = document.getElementById("explorerGridView");
  const listView = document.getElementById("explorerListView");

  if (btnGrid) btnGrid.classList.toggle("active", mode === "grid");
  if (btnList) btnList.classList.toggle("active", mode === "list");

  if (gridView) gridView.style.display = mode === "grid" ? "grid" : "none";
  if (listView) listView.style.display = mode === "list" ? "block" : "none";
}

function formatTruncatedName(name, maxLen = 26) {
  if (!name || name.length <= maxLen) return name;
  const extIdx = name.lastIndexOf(".");
  const ext = extIdx > 0 ? name.substring(extIdx) : "";
  const base = extIdx > 0 ? name.substring(0, extIdx) : name;
  const availBaseLen = maxLen - ext.length - 3;
  if (availBaseLen <= 4) return name.substring(0, maxLen - 3) + "...";
  const front = base.substring(0, Math.ceil(availBaseLen * 0.65));
  const back = base.substring(base.length - Math.floor(availBaseLen * 0.35));
  return `${front}...${back}${ext}`;
}

function renderFolderScanSummary(folderPathName, items) {
  const summaryBox = document.getElementById("folderScanSummary");
  const countEl = document.getElementById("scanTotalCount");
  const btnCountEl = document.getElementById("scanBtnCount");
  const pathEl = document.getElementById("scanCurrentPath");
  const subfolderBadgeEl = document.getElementById("scanSubfolderBadge");
  const navPillsContainer = document.getElementById("subfolderNavPills");
  const btnRun = document.getElementById("btnStartBatchFolderRun");

  if (summaryBox) summaryBox.style.display = "flex";
  if (countEl) countEl.textContent = items.length;
  if (btnCountEl) btnCountEl.textContent = items.length;
  if (pathEl) {
    pathEl.textContent = folderPathName;
    pathEl.title = folderPathName;
  }

  const subfolders = folderBatchSubfolders || [];
  if (subfolderBadgeEl) {
    subfolderBadgeEl.textContent = `📂 ${subfolders.length} thư mục con`;
  }

  // Render Subfolder Navigation Filter Pills
  if (navPillsContainer) {
    navPillsContainer.innerHTML = "";

    // "Tất cả" pill
    const allPill = document.createElement("button");
    allPill.type = "button";
    allPill.className = `subfolder-nav-pill ${activeSubfolderFilter === "ALL" ? "active" : ""}`;
    allPill.innerHTML = `<span>Tất Cả Thư Mục</span> <span class="badge-num">${items.length}</span>`;
    allPill.onclick = () => {
      activeSubfolderFilter = "ALL";
      renderFolderFilteredItems();
    };
    navPillsContainer.appendChild(allPill);

    subfolders.forEach(grp => {
      const pill = document.createElement("button");
      pill.type = "button";
      pill.className = `subfolder-nav-pill ${activeSubfolderFilter === grp.display_name ? "active" : ""}`;
      pill.innerHTML = `<span>📁 ${grp.display_name}</span> <span class="badge-num">${grp.count}</span>`;
      pill.onclick = () => {
        activeSubfolderFilter = grp.display_name;
        renderFolderFilteredItems();
      };
      navPillsContainer.appendChild(pill);
    });
  }

  renderFolderFilteredItems();

  if (btnRun) {
    btnRun.disabled = false;
    btnRun.innerHTML = `🚀 BẮT ĐẦU CHUYỂN ĐỔI (${items.length} ẢNH)`;
  }

  const mainBtn = document.getElementById("btnStartCropDown");
  if (mainBtn && currentCropSubMode === "folder") {
    mainBtn.disabled = false;
    mainBtn.innerHTML = `🚀 XỬ LÝ FOLDER (${items.length} ẢNH)`;
  }
}

function renderFolderFilteredItems() {
  const gridContainer = document.getElementById("explorerGridView");
  const tableBody = document.getElementById("explorerListTableBody");
  const subfolders = folderBatchSubfolders || [];

  // Update active pill state
  document.querySelectorAll("#subfolderNavPills .subfolder-nav-pill").forEach(p => {
    const isAll = p.textContent.includes("Tất Cả Thư Mục") && activeSubfolderFilter === "ALL";
    const isMatch = p.textContent.includes(activeSubfolderFilter) && activeSubfolderFilter !== "ALL";
    p.classList.toggle("active", isAll || isMatch);
  });

  const displayedGroups = (activeSubfolderFilter === "ALL")
    ? subfolders
    : subfolders.filter(g => g.display_name === activeSubfolderFilter);

  // 1. Render Dạng Lưới (Grid View - Windows Large Icons)
  if (gridContainer) {
    gridContainer.innerHTML = "";
    displayedGroups.forEach(grp => {
      if (displayedGroups.length > 1 || grp.display_name !== "[Thư mục gốc]") {
        const header = document.createElement("div");
        header.className = "folder-group-header";
        header.innerHTML = `
          <div class="folder-group-title">📂 ${grp.display_name}</div>
          <div class="folder-group-count">${grp.files.length} ảnh</div>
        `;
        gridContainer.appendChild(header);
      }

      grp.files.forEach(item => {
        const card = document.createElement("div");
        card.className = "explorer-grid-card";
        card.title = `${item.name} (${item.size_mb} MB) - Thư mục: ${item.folder_display}`;

        const thumbUrl = item.path
          ? `/api/local-thumbnail?path=${encodeURIComponent(item.path)}`
          : (item.rawFile ? URL.createObjectURL(item.rawFile) : "");

        const stems = computeNamingStemsJS(item.name, selectedNamingMode);

        card.innerHTML = `
          <div class="grid-card-thumb">
            <img src="${thumbUrl}" alt="${item.name}" loading="lazy" onerror="this.style.opacity='0.2'">
            <span class="thumb-badge">FULLSIZE</span>
          </div>
          <div class="grid-card-info">
            <div class="grid-card-name" title="${item.name}">${formatTruncatedName(item.name, 22)}</div>
            <div class="grid-card-meta">${item.size_mb} MB • ➔ <code>${stems.base}</code></div>
          </div>
        `;
        gridContainer.appendChild(card);
      });
    });
  }

  // 2. Render Dạng Chi Tiết Theo Hàng (Details List View)
  if (tableBody) {
    tableBody.innerHTML = "";
    let globalIndex = 0;
    displayedGroups.forEach(grp => {
      grp.files.forEach(item => {
        globalIndex++;
        const tr = document.createElement("tr");
        tr.className = "explorer-row";
        tr.title = `${item.name} (${item.folder_display})`;

        const thumbUrl = item.path
          ? `/api/local-thumbnail?path=${encodeURIComponent(item.path)}`
          : (item.rawFile ? URL.createObjectURL(item.rawFile) : "");

        const stems = computeNamingStemsJS(item.name, selectedNamingMode);

        tr.innerHTML = `
          <td class="row-thumb-cell">
            <img class="row-thumb-img" src="${thumbUrl}" alt="thumb" loading="lazy" onerror="this.style.opacity='0.2'">
          </td>
          <td class="row-name-cell">
            <span class="row-file-name" title="${item.name}">${formatTruncatedName(item.name, 32)}</span>
          </td>
          <td class="row-folder-cell">
            <span class="subfolder-badge" title="${item.folder_display}">📁 ${formatTruncatedName(item.folder_display, 16)}</span>
          </td>
          <td class="row-size-cell">${item.size_mb} MB</td>
          <td class="row-output-cell">
            <code class="mini-code fullres" title="${stems.fullres}">fullres</code>
            <code class="mini-code crop" title="${stems.crop}">crop</code>
            <code class="mini-code down" title="${stems.downsize}">downsize</code>
          </td>
        `;
        tableBody.appendChild(tr);
      });
    });
  }

  // Áp dụng đúng chế độ xem đang chọn
  setExplorerViewMode(explorerCurrentViewMode);
}

async function startProcessingFolderBatch() {
  if (folderBatchScannedItems.length === 0) {
    alert("Vui lòng chọn hoặc quét thư mục trước!");
    return;
  }

  const summaryBox = document.getElementById("folderScanSummary");
  const dashboard = document.getElementById("folderProgressDashboard");
  const title = document.getElementById("progressDashboardTitle");
  const statsPill = document.getElementById("progressStatsPill");
  const progressBar = document.getElementById("folderMainProgressBar");
  const tableBody = document.getElementById("batchLiveTableBody");
  const completeBanner = document.getElementById("batchCompleteBanner");

  if (summaryBox) summaryBox.style.display = "none";
  if (dashboard) dashboard.style.display = "block";
  if (completeBanner) completeBanner.style.display = "none";
  if (progressBar) progressBar.style.width = "0%";
  if (tableBody) tableBody.innerHTML = "";

  const total = folderBatchScannedItems.length;
  if (statsPill) statsPill.textContent = `0 / ${total} Ảnh (0%)`;
  if (title) title.textContent = `Đang chuyển đổi hàng loạt ${total} ảnh và bảo toàn thư mục...`;

  // Pre-render rows in table with subfolder, truncated names, and 3 output files
  folderBatchScannedItems.forEach((item, idx) => {
    const tr = document.createElement("tr");
    tr.id = `batchRow_${idx}`;
    const stems = computeNamingStemsJS(item.name, selectedNamingMode);
    const truncatedName = formatTruncatedName(item.name, 24);
    const truncatedFolder = formatTruncatedName(item.folder_display || "Gốc", 14);

    tr.innerHTML = `
      <td>#${idx + 1}</td>
      <td style="color:var(--text-muted);"><span class="subfolder-badge" title="${item.folder_display}">📁 ${truncatedFolder}</span></td>
      <td style="color:#fff;" title="${item.name}">${truncatedName} <span style="color:var(--text-dim);">(${item.size_mb} MB)</span></td>
      <td><code class="mini-code fullres" title="${stems.fullres}">${formatTruncatedName(stems.fullres, 18)}</code></td>
      <td><code class="mini-code crop" title="${stems.crop}">${formatTruncatedName(stems.crop, 16)}</code></td>
      <td><code class="mini-code down" title="${stems.downsize}">${formatTruncatedName(stems.downsize, 16)}</code></td>
      <td id="batchRowStatus_${idx}" style="text-align:right; color:var(--text-dim);">Chờ xử lý</td>
    `;
    tableBody.appendChild(tr);
  });

  // If local folder path:
  if (folderBatchSource === "local") {
    const statusCell0 = document.getElementById(`batchRowStatus_0`);
    if (statusCell0) statusCell0.innerHTML = `<span style="color:var(--primary); font-weight:700;">Đang xử lý toàn bộ...</span>`;

    try {
      const formData = new FormData();
      formData.append("folder_path", folderBatchLocalPath);
      formData.append("crop_mode", selectedCropMode);
      formData.append("downsize_preset", selectedDownsizePreset);
      formData.append("naming_mode", selectedNamingMode);
      formData.append("skip_existing", "false");
      if (activeOutputDir) {
        formData.append("custom_output_dir", activeOutputDir);
      }

      const res = await fetch("/api/crop-downsize/process-folder", {
        method: "POST",
        body: formData
      });
      const result = await res.json();

      if (result.success && result.results) {
        result.results.forEach((r, rIdx) => {
          const sc = document.getElementById(`batchRowStatus_${rIdx}`);
          const rw = document.getElementById(`batchRow_${rIdx}`);
          if (sc) sc.innerHTML = `<span style="color:#10b981; font-weight:700;">✓ Hoàn thành (3 file)</span>`;
          if (rw) rw.style.background = "transparent";
        });
      } else {
        folderBatchScannedItems.forEach((_, rIdx) => {
          const sc = document.getElementById(`batchRowStatus_${rIdx}`);
          if (sc) sc.innerHTML = `<span style="color:#ef4444;">Lỗi: ${result.error || "Không thành công"}</span>`;
        });
      }
    } catch (err) {
      folderBatchScannedItems.forEach((_, rIdx) => {
        const sc = document.getElementById(`batchRowStatus_${rIdx}`);
        if (sc) sc.innerHTML = `<span style="color:#ef4444;">Lỗi: ${err.message}</span>`;
      });
    }
  } else {
    // Browser files upload one by one
    for (let i = 0; i < total; i++) {
      const item = folderBatchScannedItems[i];
      const statusCell = document.getElementById(`batchRowStatus_${i}`);
      const row = document.getElementById(`batchRow_${i}`);
      if (statusCell) statusCell.innerHTML = `<span style="color:var(--primary); font-weight:700;">Đang xử lý...</span>`;
      if (row) row.style.background = "rgba(6, 182, 212, 0.08)";

      const pct = Math.round(((i) / total) * 100);
      if (progressBar) progressBar.style.width = `${pct}%`;
      if (statsPill) statsPill.textContent = `${i} / ${total} Ảnh (${pct}%)`;

      try {
        const formData = new FormData();
        formData.append("file", item.rawFile);
        formData.append("crop_mode", selectedCropMode);
        formData.append("downsize_preset", selectedDownsizePreset);
        formData.append("naming_mode", selectedNamingMode);
        formData.append("rel_dir", item.rel_dir || "");
        if (activeOutputDir) {
          formData.append("custom_output_dir", activeOutputDir);
        }

        const res = await fetch("/api/crop-downsize", {
          method: "POST",
          body: formData
        });

        if (res.ok) {
          const data = await res.json();
          if (statusCell) statusCell.innerHTML = `<span style="color:#10b981; font-weight:700;">✓ Xong 3 file (${data.elapsed_seconds}s)</span>`;
        } else {
          if (statusCell) statusCell.innerHTML = `<span style="color:#ef4444;">Lỗi</span>`;
        }
      } catch (err) {
        if (statusCell) statusCell.innerHTML = `<span style="color:#ef4444;">Lỗi kết nối</span>`;
      }
      if (row) row.style.background = "transparent";
    }
  }

  // Final 100%
  if (progressBar) progressBar.style.width = "100%";
  if (statsPill) statsPill.textContent = `${total} / ${total} Ảnh (100%)`;
  if (title) title.textContent = `Hoàn tất chuyển đổi ${total} ảnh thành ${total * 3} file chuẩn quy cách!`;
  if (completeBanner) {
    completeBanner.style.display = "flex";
    const bannerPath = document.getElementById("batchCompleteBannerPath");
    if (bannerPath) bannerPath.textContent = activeOutputDir || serverRuntimePaths.outputs_dir || "outputs";
  }
}

function resetFolderBatchView() {
  document.getElementById("folderScanSummary").style.display = "none";
  document.getElementById("folderProgressDashboard").style.display = "none";
  folderBatchScannedItems = [];
  folderBatchSubfolders = [];
  activeSubfolderFilter = "ALL";
  const mainBtn = document.getElementById("btnStartCropDown");
  if (mainBtn && currentCropSubMode === "folder") {
    mainBtn.disabled = true;
    mainBtn.innerHTML = `🚀 XỬ LÝ FOLDER (0 ẢNH)`;
  }
}

// =================== LIGHTBOX PREVIEW ===================
function openFullPreview(imgId) {
  const img = document.getElementById(imgId);
  const lightbox = document.getElementById("imageLightbox");
  const lightboxImg = document.getElementById("lightboxImg");
  if (img && lightbox && lightboxImg) {
    lightboxImg.src = img.src;
    lightbox.style.display = "flex";
  }
}

function closeLightbox() {
  const lightbox = document.getElementById("imageLightbox");
  if (lightbox) lightbox.style.display = "none";
}

// ==============================================================================
// 3D MATERIAL STUDIO (V-RAY & CORONA) LOGIC
// ==============================================================================
let currentMatSubMode = "single";
let materialScenePresetManifest = null;
const MATERIAL_STUDIO_LIGHT_REFERENCE_ANGLE = 75;
const WOOD_MATERIAL_SCENE_PRESETS = new Set(["wood_corner", "wood_product_v1", "wood_reference_v1"]);

function isWoodMaterialScenePreset(presetId) {
  return WOOD_MATERIAL_SCENE_PRESETS.has(presetId);
}

async function loadMaterialScenePresetManifest() {
  if (materialScenePresetManifest) return materialScenePresetManifest;
  const response = await fetch("/static/studio/scene-presets.json", { cache: "no-cache" });
  if (!response.ok) throw new Error("Không tải được danh sách khung cảnh vật liệu.");
  const manifest = await response.json();
  if (manifest?.schema_version !== 1 || !manifest.presets || !manifest.presets.wood_corner
    || !manifest.presets.wood_product_v1 || !manifest.presets.wood_reference_v1 || !manifest.presets.studio
    || !manifest.quality_profiles?.fast || !manifest.quality_profiles?.balanced || !manifest.quality_profiles?.detail) {
    throw new Error("Danh sách khung cảnh không đúng phiên bản hỗ trợ.");
  }
  materialScenePresetManifest = manifest;
  return manifest;
}

function readSavedMaterialScenePreset() {
  try {
    const value = localStorage.getItem("upgrade4k.materialStudio.scenePreset.v1");
    return value === "studio" || isWoodMaterialScenePreset(value)
      ? value
      : materialScenePresetManifest?.default_preset || "wood_product_v1";
  } catch (_) {
    return materialScenePresetManifest?.default_preset || "wood_product_v1";
  }
}

function readSavedMaterialPreviewQuality() {
  try {
    const value = localStorage.getItem("upgrade4k.materialStudio.previewQuality.v1");
    return value === "fast" || value === "detail" ? value : "balanced";
  } catch (_) {
    return "balanced";
  }
}

function getMaterialScenePresetSpec(presetId) {
  const raw = materialScenePresetManifest?.presets?.[presetId];
  if (!raw) return null;
  const result = raw.extends
    ? getMaterialScenePresetSpec(raw.extends)
    : {};
  const merged = { ...JSON.parse(JSON.stringify(result || {})) };
  for (const [key, value] of Object.entries(raw)) {
    if (key === "extends") continue;
    if (value && typeof value === "object" && !Array.isArray(value) && merged[key] && typeof merged[key] === "object") {
      merged[key] = { ...merged[key], ...JSON.parse(JSON.stringify(value)) };
    } else {
      merged[key] = JSON.parse(JSON.stringify(value));
    }
  }
  return { ...merged, preset_id: presetId };
}

function fitMaterialSceneCameraPose(sceneSpec, aspect, cameraPose = null) {
  if (!sceneSpec) return null;
  if (isWoodMaterialScenePreset(sceneSpec.preset_id)
    && !["sphere", "product_ring"].includes(mat3dSceneState.activeModelType)) return null;
  if (sceneSpec.preset_id === "studio" && !["sphere", "shader_ball", "product_ring"].includes(mat3dSceneState.activeModelType)) return null;
  const cameraSpec = sceneSpec.camera || {};
  const source = { ...cameraSpec, ...(cameraSpec.locked === true ? {} : (cameraPose || {})) };
  return window.MaterialSceneCameraFraming?.fitSceneCamera(source, sceneSpec.sphere, aspect) || null;
}

function applyMaterialSceneCameraFit(sceneSpec, aspect, camera = mat3dSceneState.camera, controls = mat3dSceneState.controls) {
  if (!camera || !controls) return false;
  const pose = fitMaterialSceneCameraPose(sceneSpec, aspect, {
    position: camera.position.toArray(),
    target: controls.target.toArray(),
    fov: camera.fov
  });
  if (!pose) return false;
  camera.position.fromArray(pose.position);
  camera.fov = pose.fov;
  camera.updateProjectionMatrix();
  controls.target.fromArray(pose.target);
  controls.update();
  return true;
}

function saveMaterialSceneCamera() {
  const camera = mat3dSceneState.camera;
  const controls = mat3dSceneState.controls;
  if (!camera || !controls || !mat3dSceneState.scenePreset) return;
  const value = {
    position: camera.position.toArray(),
    quaternion: camera.quaternion.toArray(),
    target: controls.target.toArray(),
    fov: camera.fov,
    user_adjusted: Boolean(mat3dSceneState.cameraCustomized)
  };
  try {
    localStorage.setItem(`upgrade4k.materialStudio.camera.v1.${mat3dSceneState.scenePreset}`, JSON.stringify(value));
  } catch (_) {}
}

function restoreMaterialSceneCamera(camera, controls, presetId) {
  try {
    const value = JSON.parse(localStorage.getItem(`upgrade4k.materialStudio.camera.v1.${presetId}`) || "null");
    if (!Array.isArray(value?.position) || value.position.length !== 3
      || !Array.isArray(value?.quaternion) || value.quaternion.length !== 4
      || !Array.isArray(value?.target) || value.target.length !== 3) return false;
    const numbers = [...value.position, ...value.quaternion, ...value.target, Number(value.fov)];
    if (!numbers.every(Number.isFinite) || Number(value.fov) < 10 || Number(value.fov) > 100) return false;
    camera.position.fromArray(value.position);
    camera.quaternion.fromArray(value.quaternion);
    camera.fov = Number(value.fov);
    camera.updateProjectionMatrix();
    controls.target.fromArray(value.target);
    controls.update();
    mat3dSceneState.cameraCustomized = value.user_adjusted === true;
    return true;
  } catch (_) {
    return false;
  }
}

let mat3dSceneState = {
  initialized: false,
  initializing: false,
  scenePreset: readSavedMaterialScenePreset(),
  previewQuality: readSavedMaterialPreviewQuality(),
  sceneSpec: null,
  sceneBackdropObjects: [],
  woodCornerGroup: null,
  woodCornerFloorMaterial: null,
  woodCornerWallMaterial: null,
  woodCornerFloor: null,
  woodCornerWall: null,
  woodCornerBaseboard: null,
  scene: null,
  camera: null,
  renderer: null,
  controls: null,
  sphereMesh: null,
  floorMesh: null,
  wallMesh: null,
  leftWallGroup: null,
  windowGroup: null,
  sphereMaterial: null,
  tableMaterial: null,
  currentTexture: null,
  currentNormalMap: null,
  currentBumpMap: null,
  currentNoiseMap: null,
  previewLoadToken: 0,
  currentImageElement: null,
  currentImageUrl: "/sample/MELAMINE%20S6/21334-bitmap-van-go-mdf-phu-melamine-s6-crop.jpg",
  currentFile: null,
  currentFileName: "21334-bitmap-van-go-mdf-phu-melamine-s6-crop.jpg",
  currentFilePath: "sample/MELAMINE S6/21334-bitmap-van-go-mdf-phu-melamine-s6-crop.jpg",
  currentCameraPreset: "angle",
  cameraCustomized: false,
  activeModelType: "sphere",
  activeModelGroup: null,
  models: {
    sphere: null,
    shader_ball: null,
    product_ring: null
  },
  tableGroup: null,
  lightsGroup: null,
  keyLight: null,
  keyLightBasePos: null,
  fillLight: null,
  ambientLight: null,
  envTexture: null,
  envRenderTarget: null,
  pathTracerCanvas: null,
  cyclesPreviewImage: null,
  cyclesPreviewStatus: null,
  realtimeEngine: {
    enabled: false, // MẶC ĐỊNH TẮT (Chế độ Preview Thường 60fps, khi nào người dùng bấm mới kích hoạt)
    pathTracer: null,
    pathTracerRuntimePromise: null,
    pathTracerUpdateTimer: null,
    pathTracerLightingTimer: null,
    pathTracerActivationToken: 0,
    pathTracerLastHudUpdate: 0,
    isInteracting: false,
    accuratePreviewActive: false,
    lastAccuratePreviewFrameAt: 0,
    turntable: false,
    lightAngle: 75,
    currentEnvPreset: "window_sun"
  },
  params: {
    name: "Wood_Melamine_ML6000",
    workflow: "roughness",
    level: 1.0,
    roughness: 0.28,
    bumpAmount: 0.35,
    ior: 1.52,
    metalness: 0.0,
    clearcoat: 0.0,
    tilingU: 1.0,
    tilingV: 1.0,
    textureScale: 1.0,
    rotation: 0.0,
    uvCropCenterU: 0.5,
    uvCropCenterV: 0.5,
    uvCropSizeU: 1.0,
    uvCropSizeV: 1.0,
    rendererTarget: "both"
  }
};

const MAT_PRESETS = {
  wood_melamine: {
    name: "Wood_Melamine",
    roughness: 0.28,
    ior: 1.50,
    bump: 0.20,
    metal: 0.0,
    workflow: "roughness"
  },
  wood_natural: {
    name: "Wood_Natural",
    roughness: 0.45,
    ior: 1.52,
    bump: 0.45,
    metal: 0.0,
    workflow: "roughness"
  },
  marble_gloss: {
    name: "Marble_Glossy",
    roughness: 0.08,
    ior: 1.58,
    bump: 0.05,
    metal: 0.0,
    workflow: "roughness"
  },
  ceramic_tile: {
    name: "Ceramic_Tile",
    roughness: 0.15,
    ior: 1.54,
    bump: 0.15,
    metal: 0.0,
    workflow: "roughness"
  },
  concrete_matte: {
    name: "Concrete_Matte",
    roughness: 0.85,
    ior: 1.50,
    bump: 0.60,
    metal: 0.0,
    workflow: "roughness"
  },
  metal_brushed: {
    name: "Metal_Brushed",
    roughness: 0.30,
    ior: 2.50,
    bump: 0.20,
    metal: 1.0,
    workflow: "roughness"
  }
};

// 1. Chuyển đổi Sub-mode trong tab Material 3D (Single vs Batch)
function switchMatSubMode(mode) {
  currentMatSubMode = mode;
  document.getElementById("btnMatSubModeSingle").classList.toggle("active", mode === "single");
  document.getElementById("btnMatSubModeBatch").classList.toggle("active", mode === "batch");

  const singleView = document.getElementById("matSubViewSingle");
  const batchView = document.getElementById("matSubViewBatch");
  if (singleView) singleView.style.display = mode === "single" ? "grid" : "none";
  if (batchView) batchView.style.display = mode === "batch" ? "grid" : "none";

  if (mode === "single" && mat3dSceneState.initialized) {
    onMatWindowResize();
  }
}

// 2. Thuật toán tạo Procedural Studio HDR Canvas chuyên nghiệp cho PBR Environment
function generateStudioHDRCanvas(preset = "corona_studio") {
  const canvas = document.createElement("canvas");
  canvas.width = 1024;
  canvas.height = 512;
  const ctx = canvas.getContext("2d");

  // 1. Phông nền Studio Gradient (Vignette)
  let bgGrad = ctx.createLinearGradient(0, 0, 0, 512);
  if (preset === "dark_luxury") {
    bgGrad.addColorStop(0, "#080b11");
    bgGrad.addColorStop(0.5, "#0f1624");
    bgGrad.addColorStop(1, "#05070a");
  } else if (preset === "softbox_clean") {
    bgGrad.addColorStop(0, "#cbd5e1");
    bgGrad.addColorStop(0.5, "#e2e8f0");
    bgGrad.addColorStop(1, "#94a3b8");
  } else { // window_sun & corona_studio: Tông kiến trúc ấm áp sang trọng
    bgGrad.addColorStop(0, "#141923");
    bgGrad.addColorStop(0.45, "#222c3d");
    bgGrad.addColorStop(0.65, "#161b26");
    bgGrad.addColorStop(1, "#0b0f17");
  }
  ctx.fillStyle = bgGrad;
  ctx.fillRect(0, 0, 1024, 512);

  // Helper vẽ Softbox Studio có lõi sáng rực rỡ và rìa loang mềm (Feathered Diffuser)
  const drawSoftbox = (cx, cy, w, h, colorCore, colorEdge, angle = 0) => {
    ctx.save();
    ctx.translate(cx, cy);
    if (angle !== 0) ctx.rotate(angle);
    const grad = ctx.createRadialGradient(0, 0, 10, 0, 0, Math.max(w, h));
    grad.addColorStop(0.0, colorCore);
    grad.addColorStop(0.45, colorCore);
    grad.addColorStop(0.8, colorEdge);
    grad.addColorStop(1.0, "rgba(0,0,0,0)");
    ctx.fillStyle = grad;
    ctx.fillRect(-w, -h, w * 2, h * 2);
    ctx.restore();
  };

  if (preset === "window_sun" || preset === "corona_studio") {
    // A. Key Softbox chính trước-trái (Nắng cửa sổ 5500K)
    drawSoftbox(310, 160, 140, 95, "rgba(255, 252, 244, 1.0)", "rgba(255, 235, 205, 0.4)", -0.12);
    // B. Tấm trần chiếu sáng Softbox trên đỉnh (Top Studio Light Panel)
    drawSoftbox(512, 60, 240, 50, "rgba(255, 255, 255, 0.95)", "rgba(240, 245, 255, 0.3)", 0);
    // C. Fill Softbox trước-phải (Trắng ánh lam dịu)
    drawSoftbox(730, 180, 110, 85, "rgba(220, 238, 255, 0.85)", "rgba(180, 210, 245, 0.25)", 0.18);
    // D. Dải Rim Light sau lưng tạo viền phản xạ sắc nét (Fresnel Rim)
    drawSoftbox(940, 190, 45, 130, "rgba(255, 255, 255, 0.95)", "rgba(255, 245, 230, 0.25)", 0);
    drawSoftbox(80, 190, 45, 130, "rgba(255, 255, 255, 0.95)", "rgba(255, 245, 230, 0.25)", 0);
    // E. Sàn hắt sáng nhẹ (Ground bounce)
    drawSoftbox(512, 420, 360, 65, "rgba(215, 175, 120, 0.45)", "rgba(140, 95, 50, 0.0)", 0);
  } else if (preset === "dark_luxury") {
    // Rim lights kép cực kỳ sắc sảo cho chất liệu bóng bẩy
    drawSoftbox(250, 160, 80, 120, "rgba(255, 255, 255, 1.0)", "rgba(255, 245, 220, 0.35)", -0.2);
    drawSoftbox(770, 160, 80, 120, "rgba(220, 240, 255, 0.95)", "rgba(180, 215, 255, 0.3)", 0.2);
    drawSoftbox(512, 50, 180, 40, "rgba(255, 255, 255, 0.9)", "rgba(255, 255, 255, 0.2)", 0);
  } else { // softbox_clean: Studio chụp ảnh sản phẩm vô cực
    drawSoftbox(330, 150, 170, 110, "rgba(255, 255, 255, 1.0)", "rgba(250, 250, 255, 0.5)", -0.1);
    drawSoftbox(690, 150, 160, 105, "rgba(255, 255, 255, 0.95)", "rgba(245, 248, 255, 0.45)", 0.1);
    drawSoftbox(512, 50, 320, 45, "rgba(255, 255, 255, 0.92)", "rgba(255, 255, 255, 0.35)", 0);
  }

  return canvas;
}

// 2b. Khởi tạo procedural PMREM Environment Map cho Studio
function createStudioEnvironmentMap(renderer, preset = "corona_studio") {
  try {
    if (mat3dSceneState.envRenderTarget) {
      mat3dSceneState.envRenderTarget.dispose();
      mat3dSceneState.envRenderTarget = null;
      mat3dSceneState.envTexture = null;
    } else if (mat3dSceneState.envTexture) {
      mat3dSceneState.envTexture.dispose();
      mat3dSceneState.envTexture = null;
    }
    const pmremGenerator = new THREE.PMREMGenerator(renderer);
    pmremGenerator.compileEquirectangularShader();

    const canvas = generateStudioHDRCanvas(preset);
    const canvasTexture = new THREE.CanvasTexture(canvas);
    canvasTexture.mapping = THREE.EquirectangularReflectionMapping;

    const renderTarget = pmremGenerator.fromEquirectangular(canvasTexture);
    pmremGenerator.dispose();
    canvasTexture.dispose();

    mat3dSceneState.envTexture = renderTarget.texture;
    mat3dSceneState.envRenderTarget = renderTarget;
    if (mat3dSceneState.scene) {
      mat3dSceneState.scene.environment = renderTarget.texture;
    }
    return renderTarget.texture;
  } catch (err) {
    console.warn("Không thể khởi tạo PMREM Environment Map:", err);
    return null;
  }
}

// ==============================================================================
// 4 DÁNG MẪU VẬT THỂ TEST CHUẨN 3D (SHADER BALL, VÁN GỖ, HỘP VÁT, QUẢ CẦU)
// ==============================================================================

// Chiều cao tiêu chuẩn mặt bàn Studio kiến trúc (m)
const STUDIO_TABLE_HEIGHT = 0.82;

// Dựng Chiếc Bàn Studio Kiến Trúc (Studio Architectural Table)
function createStudioTableModel(backdropMaterial) {
  const tableGroup = new THREE.Group();
  tableGroup.name = "studio_table_group";

  const TABLE_HEIGHT = 0.85;
  const TABLE_WIDTH = 2.2;
  const TABLE_DEPTH = 1.2;
  const TABLE_THICKNESS = 0.045;

  // Chất liệu bàn trung tính Studio (Neutral Architectural Matte Gray)
  // Vi hạt mịn khuếch tán triệt tiêu hoàn toàn moiré và hiện tượng nhấp nháy ánh sáng
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#555e6d"; // Xám trung tính studio dịu mắt
  ctx.fillRect(0, 0, 128, 128);
  const imgData = ctx.getImageData(0, 0, 128, 128);
  const d = imgData.data;
  for (let i = 0; i < d.length; i += 4) {
    const grain = (Math.random() - 0.5) * 8;
    d[i] = Math.min(255, Math.max(0, d[i] + grain));
    d[i + 1] = Math.min(255, Math.max(0, d[i + 1] + grain));
    d[i + 2] = Math.min(255, Math.max(0, d[i + 2] + grain));
  }
  ctx.putImageData(imgData, 0, 0);
  const tableTex = new THREE.CanvasTexture(canvas);
  tableTex.wrapS = THREE.RepeatWrapping;
  tableTex.wrapT = THREE.RepeatWrapping;
  tableTex.repeat.set(6, 6);

  const tableMat = new THREE.MeshStandardMaterial({
    map: tableTex,
    color: 0xffffff,
    roughness: 0.65,
    metalness: 0.03
  });
  mat3dSceneState.tableMaterial = tableMat;

  // 1. Mặt bàn chính (Một khối đặc duy nhất - Không có mesh viền chồng lấn để triệt tiêu Z-Fighting)
  const topGeo = new THREE.BoxGeometry(TABLE_WIDTH, TABLE_THICKNESS, TABLE_DEPTH);
  const tableTop = new THREE.Mesh(topGeo, tableMat);
  tableTop.position.set(0, TABLE_HEIGHT - TABLE_THICKNESS / 2, 0);
  tableTop.receiveShadow = true;
  tableTop.castShadow = true;
  tableGroup.add(tableTop);

  // 2. Khung đỡ dầm bàn (Nằm hoàn toàn bên dưới mặt bàn, không chồng lấn mặt trên)
  const frameMat = new THREE.MeshStandardMaterial({
    color: 0x334155,
    roughness: 0.5,
    metalness: 0.15
  });
  const apronLongGeo = new THREE.BoxGeometry(TABLE_WIDTH - 0.16, 0.04, 0.025);
  const apron1 = new THREE.Mesh(apronLongGeo, frameMat);
  apron1.position.set(0, TABLE_HEIGHT - TABLE_THICKNESS - 0.02, -(TABLE_DEPTH / 2 - 0.08));
  apron1.castShadow = true;
  tableGroup.add(apron1);

  const apron2 = new THREE.Mesh(apronLongGeo, frameMat);
  apron2.position.set(0, TABLE_HEIGHT - TABLE_THICKNESS - 0.02, (TABLE_DEPTH / 2 - 0.08));
  apron2.castShadow = true;
  tableGroup.add(apron2);

  // 3. 4 Chân bàn tối giản màu xám đậm
  const legHeight = TABLE_HEIGHT - TABLE_THICKNESS;
  const legGeo = new THREE.BoxGeometry(0.055, legHeight, 0.055);
  const legPositions = [
    [-0.95, legHeight / 2, -0.48],
    [ 0.95, legHeight / 2, -0.48],
    [-0.95, legHeight / 2,  0.48],
    [ 0.95, legHeight / 2,  0.48]
  ];

  legPositions.forEach(pos => {
    const leg = new THREE.Mesh(legGeo, frameMat);
    leg.position.set(pos[0], pos[1], pos[2]);
    leg.castShadow = true;
    leg.receiveShadow = true;
    tableGroup.add(leg);
  });

  return tableGroup;
}

function createWoodCornerScene(scene, sceneSpec) {
  const room = sceneSpec?.room || {};
  const floorY = Number(room.floor_y || 0.795);
  const floorSize = Number(room.floor_size || 14);
  const wallWidth = Number(room.wall_width || 10);
  const wallHeight = Number(room.wall_height || 5);
  const wallZ = Number(room.wall_z ?? -2.2);
  const wallY = Number(room.wall_center_y || 2.5);
  const floorMaterial = new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: 0.65, metalness: 0 });
  const wallMaterial = new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: 0.65, metalness: 0 });
  const group = new THREE.Group();
  group.name = "material_scene_wood_corner";

  const floor = new THREE.Mesh(new THREE.PlaneGeometry(floorSize, floorSize), floorMaterial);
  floor.name = "Wood Corner Floor";
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = floorY;
  floor.receiveShadow = true;
  group.add(floor);

  const wall = new THREE.Mesh(new THREE.PlaneGeometry(wallWidth, wallHeight), wallMaterial);
  wall.name = "Wood Corner Back Wall";
  wall.position.set(0, wallY, wallZ);
  wall.receiveShadow = true;
  group.add(wall);

  const baseboardHeight = Number(room.baseboard_height || 0.12);
  const baseboardDepth = Number(room.baseboard_depth || 0.06);
  const baseboard = new THREE.Mesh(
    new THREE.BoxGeometry(Number(room.baseboard_width || wallWidth), baseboardHeight, baseboardDepth),
    wallMaterial
  );
  baseboard.name = "Wood Corner Baseboard";
  baseboard.position.set(0, floorY + baseboardHeight / 2, Number(room.baseboard_z ?? wallZ + baseboardDepth / 2));
  baseboard.castShadow = true;
  baseboard.receiveShadow = true;
  group.add(baseboard);

  scene.add(group);
  mat3dSceneState.woodCornerGroup = group;
  mat3dSceneState.woodCornerFloorMaterial = floorMaterial;
  mat3dSceneState.woodCornerWallMaterial = wallMaterial;
  mat3dSceneState.woodCornerFloor = floor;
  mat3dSceneState.woodCornerWall = wall;
  mat3dSceneState.woodCornerBaseboard = baseboard;
  group.visible = false;
}

function syncWoodCornerRoomMaterials() {
  const state = mat3dSceneState;
  const floorMaterial = state.woodCornerFloorMaterial;
  const wallMaterial = state.woodCornerWallMaterial;
  if (!floorMaterial || !wallMaterial) return;
  const active = studioMatState.materials?.[studioMatState.activeIdx];
  const params = active?.params || state.params || {};
  const level = Math.max(0, Math.min(1, Number(params.level ?? state.params.level) || 0));
  const roughness = Math.max(0, Math.min(1, Number(params.roughness ?? state.params.roughness) || 0));
  const legacyBumpAmount = Math.max(0, Math.min(1, Number(params.bump ?? params.bumpAmount ?? state.params.bumpAmount) || 0));
  let surface = null;
  try { if (active) surface = resolveMaterialSurface(active); } catch (_) {}
  const heightTexture = surface?.maps.height.enabled ? state.currentBumpMap : null;
  const normalTexture = surface?.maps.normal.enabled ? state.currentNormalMap : null;
  const noiseTarget = params.noise_target || "refraction";
  const noiseTexture = state.currentNoiseMap;
  const sources = {
    map: [state.currentTexture, "base_color"],
    bumpMap: [heightTexture, "height"],
    normalMap: [normalTexture, "normal"],
    roughnessMap: [noiseTarget === "roughness" ? noiseTexture : null, "noise"],
    transmissionMap: [noiseTarget === "refraction" ? noiseTexture : null, "noise"],
    alphaMap: [noiseTarget === "opacity" ? noiseTexture : null, "noise"],
  };
  const room = state.sceneSpec?.room || {};
  const roomRepeatU = Number(room.room_repeat_u || 5);
  const roomRepeatV = Number(room.room_repeat_v || 3);
  const configure = (material, surfaceName, floorSurface) => {
    material.userData = material.userData || {};
    const cache = material.userData.studioTextureClones || (material.userData.studioTextureClones = {});
    let textureChanged = false;
    for (const [property, [source, role]] of Object.entries(sources)) {
      const previous = cache[property];
      if (previous?.source !== source) {
        previous?.texture?.dispose();
        const texture = source ? source.clone() : null;
        cache[property] = { source, texture };
        material[property] = texture;
        textureChanged = true;
      }
      const texture = cache[property]?.texture;
      if (texture) {
        texture.userData = texture.userData || {};
        const geometryRole = floorSurface ? "room_floor" : "room_wall";
        const uv = resolveMaterialMapUV(active, role, geometryRole);
        const signature = JSON.stringify(uv);
        if (texture.userData.studioSignature !== signature) {
          texture.wrapS = THREE.RepeatWrapping;
          texture.wrapT = THREE.RepeatWrapping;
          if (uv) applyMaterialUvTransform(texture, uv);
          texture.userData.studioSignature = signature;
        }
      }
    }
    material.color.setScalar(level);
    material.roughness = roughness;
    material.metalness = Math.max(0, Math.min(1, Number(params.metalness ?? state.params.metalness) || 0));
    material.ior = Math.max(0, Math.min(3, Number(params.ior ?? state.params.ior) || 1.52));
    material.bumpScale = legacyBumpAmount * (surface?.height_amount ?? 1) * materialBumpDistanceMeters(params);
    const normalStrength = legacyBumpAmount * (surface?.normal_strength ?? 1);
    material.normalScale.set(normalStrength, normalStrength);
    material.transmission = Math.max(0, Math.min(1, Number(params.refract_amount ?? state.params.transmission) || 0));
    material.opacity = Math.max(0, Math.min(1, Number(params.opacity ?? 1)));
    material.transparent = material.opacity < 1 || noiseTarget === "opacity";
    if (textureChanged) material.needsUpdate = true;
  };
  configure(floorMaterial, "floor", true);
  configure(wallMaterial, "wall", false);
}

// 1. Quả Cầu Vật Liệu Tròn (Material Sphere trên mặt bàn xám)
function createSphereModel(material) {
  const group = new THREE.Group();
  group.name = "model_sphere";

  const radius = 0.48;
  const sphere = new THREE.Mesh(
    new THREE.SphereGeometry(radius, 64, 48),
    material
  );
  // Đáy quả cầu chạm chuẩn xác mặt bàn tại Y = 0.85
  sphere.position.set(0, 0.85 + radius, 0);
  sphere.castShadow = true;
  sphere.receiveShadow = true;
  group.add(sphere);

  mat3dSceneState.sphereMesh = sphere;
  return group;
}

function createProductRingModel(material) {
  const group = new THREE.Group();
  group.name = "model_product_ring";

  const shellGeometry = window.createProductRingGeometry(THREE, 0.48, 0.205, 128, 256);
  const shell = new THREE.Mesh(shellGeometry, material);
  shell.name = "Material Preview Product Ring";
  shell.position.set(0, 0.85 + 0.48, 0);
  shell.castShadow = true;
  shell.receiveShadow = true;
  group.add(shell);

  const bezel = new THREE.Mesh(
    new THREE.TorusGeometry(0.205, 0.025, 24, 192),
    material
  );
  bezel.name = "Material Preview Product Ring Bezel";
  bezel.position.set(0, 0.85 + 0.48, Math.sqrt(0.48 ** 2 - 0.205 ** 2));
  bezel.castShadow = true;
  bezel.receiveShadow = true;
  group.add(bezel);

  const faceMaterial = new THREE.MeshPhysicalMaterial({
    color: 0xf3f3f1,
    roughness: 0.28,
    metalness: 0,
    ior: 1.52,
    clearcoat: 0.18,
    clearcoatRoughness: 0.12
  });
  const faceGeometry = new THREE.CylinderGeometry(0.17, 0.17, 0.026, 64);
  faceGeometry.rotateX(Math.PI / 2);
  const face = new THREE.Mesh(faceGeometry, faceMaterial);
  face.name = "Material Preview Product Ring Face";
  face.position.set(0, 0.85 + 0.48, 0.35);
  face.castShadow = true;
  face.receiveShadow = true;
  group.add(face);

  return group;
}

// 2. Official Archviz Shader Ball (Chuẩn V-Ray / Corona Studio)
function createShaderBallModel(material, backdropMaterial) {
  const group = new THREE.Group();
  group.name = "model_shader_ball";

  // Vật liệu lõi gương đen bóng sâu (Black Glossy Reflection Core như V-Ray/Corona)
  const coreMat = new THREE.MeshPhysicalMaterial({
    color: 0x111317,
    roughness: 0.06,
    metalness: 0.25,
    clearcoat: 1.0,
    clearcoatRoughness: 0.04,
    ior: 1.65,
    reflectivity: 0.85
  });
  mat3dSceneState.coreMaterial = coreMat;

  // Vật liệu chân đế studio xám đen nhám
  const baseMat = new THREE.MeshStandardMaterial({
    color: 0x222834,
    roughness: 0.55,
    metalness: 0.08
  });
  mat3dSceneState.baseMaterial = baseMat;

  // Nạp Official GLTF Shader Ball (USD Khronos Archviz Standard)
  if (typeof THREE.GLTFLoader !== "undefined") {
    const loader = new THREE.GLTFLoader();
    loader.load("/static/libs/USDShaderBall.glb", (gltf) => {
      const gltfScene = gltf.scene;
      const box = new THREE.Box3().setFromObject(gltfScene);
      const size = new THREE.Vector3();
      box.getSize(size);
      const targetHeight = 0.72; // Chiều cao chuẩn 0.72m
      const s = targetHeight / (size.y || 1);
      gltfScene.scale.set(s, s, s);

      // Đặt đáy chân đế nằm chuẩn xác trên mặt bàn tại Y = 0.85
      const adjustedMinY = box.min.y * s;
      gltfScene.position.set(0, 0.85 - adjustedMinY, 0);
      gltfScene.rotation.y = 0.0; // V-carve notch hướng thẳng ra mặt trước camera

      gltfScene.traverse((child) => {
        if (child.isMesh) {
          child.castShadow = true;
          child.receiveShadow = true;
          if (child.name === "core") {
            child.material = coreMat;
          } else if (child.name === "base") {
            child.material = baseMat;
          } else {
            // material_surface và sss_bars nhận vật liệu chính của người dùng
            child.material = mat3dSceneState.sphereMaterial || material;
          }
        }
      });

      // Dọn dẹp mesh placeholder và đưa GLTF Shader Ball vào
      while (group.children.length > 0) {
        group.remove(group.children[0]);
      }
      group.add(gltfScene);
      resetRealtimePass();
    }, undefined, (err) => {
      console.warn("Lỗi tải USDShaderBall.glb, sử dụng procedural:", err);
    });
  }

  // Khởi tạo placeholder tức thì trong tích tắc lúc nạp
  const scale = 0.55;
  const topDome = new THREE.Mesh(
    new THREE.SphereGeometry(0.88 * scale, 48, 24, 0, Math.PI * 2, 0, Math.PI * 0.44),
    material
  );
  topDome.position.y = 0.85 + 0.94 * scale;
  topDome.castShadow = true;
  topDome.receiveShadow = true;
  group.add(topDome);

  const innerSphere = new THREE.Mesh(
    new THREE.SphereGeometry(0.64 * scale, 32, 24),
    coreMat
  );
  innerSphere.position.y = 0.85 + 0.90 * scale;
  innerSphere.castShadow = true;
  innerSphere.receiveShadow = true;
  group.add(innerSphere);

  const standBase = new THREE.Mesh(
    new THREE.CylinderGeometry(0.55 * scale, 0.72 * scale, 0.18 * scale, 48),
    baseMat
  );
  standBase.position.y = 0.85 + 0.09 * scale;
  standBase.receiveShadow = true;
  standBase.castShadow = true;
  group.add(standBase);

  return group;
}

// Chuyển đổi Dáng Mẫu Test trong Viewport
function switchTestModel(type) {
  if (!mat3dSceneState.models[type]) return;
  const rt = mat3dSceneState.realtimeEngine;
  if (type === "product_ring" && rt.enabled) {
    toggleRealtimeRender(true);
    showToast("🪵 Đã chuyển sang preview vỏ vòng; GPU path tracing realtime chưa hỗ trợ mẫu này, Cycles vẫn render được.");
  }
  mat3dSceneState.activeModelType = type;

  // Ẩn tất cả các model, chỉ hiển thị model được chọn
  Object.keys(mat3dSceneState.models).forEach(key => {
    const m = mat3dSceneState.models[key];
    if (m) m.visible = (key === type);
  });

  mat3dSceneState.activeModelGroup = mat3dSceneState.models[type];
  if (mat3dSceneState.activeModelGroup) {
    const room = mat3dSceneState.sceneSpec?.room || {};
    const floorY = Number(room.floor_y ?? 0.795);
    const woodRoom = isWoodMaterialScenePreset(mat3dSceneState.scenePreset);
    const sceneFloorOffset = woodRoom ? floorY - 0.85 : 0;
    const sphereSpec = mat3dSceneState.sceneSpec?.sphere || {};
    const modelX = woodRoom && ["sphere", "product_ring"].includes(type)
      ? Number(sphereSpec.position?.[0] || 0) : 0;
    mat3dSceneState.activeModelGroup.position.set(modelX, sceneFloorOffset, 0);
  }

  // Cập nhật nút bấm
  document.querySelectorAll(".vp-icon-btn.model-btn").forEach(btn => btn.classList.remove("active"));
  const btnId = `btnModel${type.split("_").map(w => w.charAt(0).toUpperCase() + w.slice(1)).join("")}`;
  const activeBtn = document.getElementById(btnId);
  if (activeBtn) activeBtn.classList.add("active");

  // Cập nhật text HUD
  const hudModel = document.getElementById("hudModelVal");
  if (hudModel) {
    const names = {
      shader_ball: "Shader Ball Pro",
      plank: "Tấm Ván Gỗ Sàn",
      box: "Hộp Vát Cạnh",
      sphere: "Quả Cầu Tròn",
      product_ring: "Vỏ vòng 21006"
    };
    hudModel.textContent = names[type] || type;
  }

  const modelSelector = document.getElementById("selMatPreviewModel");
  if (modelSelector) modelSelector.value = type;

  if (rt.pathTracer && type !== "product_ring") {
    rt.pathTracer.updateModel(type);
  }

  resetRealtimePass();
}

function changeMaterialPreviewModel(type) {
  if (!["sphere", "product_ring"].includes(type)) return;
  switchTestModel(type);
  const active = studioMatState.materials[studioMatState.activeIdx];
  if (active) {
    active.preview_model = type;
    scheduleMaterialDocumentSave(active);
  }
  queueAccurateMaterialPreview(300);
}

function setMatScenePreset(presetId, options = {}) {
  const nextSpec = getMaterialScenePresetSpec(presetId);
  if (!nextSpec) {
    showToast("⚠️ Khung cảnh vật liệu không hợp lệ.");
    return false;
  }
  const changed = mat3dSceneState.scenePreset !== presetId;
  mat3dSceneState.scenePreset = presetId;
  mat3dSceneState.sceneSpec = nextSpec;
  const selector = document.getElementById("selMatScenePreset");
  if (selector) selector.value = presetId;
  if (options.persist !== false) {
    try { localStorage.setItem("upgrade4k.materialStudio.scenePreset.v1", presetId); } catch (_) {}
  }
  window.MaterialRenderSettings?.setPreset(presetId);

  if (!mat3dSceneState.initialized) return true;
  mat3dSceneState.sceneBackdropObjects.forEach(object => { if (object) object.visible = presetId === "studio"; });
  const isWoodCorner = isWoodMaterialScenePreset(presetId);
  if (mat3dSceneState.woodCornerGroup) mat3dSceneState.woodCornerGroup.visible = isWoodCorner;
  const floorY = Number(nextSpec.room?.floor_y ?? 0.795);
  const spherePosition = nextSpec.sphere?.position || [0, floorY + 0.48, 0];
  Object.entries(mat3dSceneState.models).forEach(([type, group]) => {
    if (!group) return;
    const verticalOffset = isWoodCorner ? floorY - 0.85 : 0;
    const horizontalOffset = isWoodCorner && ["sphere", "product_ring"].includes(type) ? Number(spherePosition[0] || 0) : 0;
    group.position.set(horizontalOffset, verticalOffset, 0);
    group.visible = type === mat3dSceneState.activeModelType;
  });

  const cameraPreset = nextSpec.camera || {};
  const cameraLocked = cameraPreset.locked === true;
  if (mat3dSceneState.controls) mat3dSceneState.controls.enabled = !cameraLocked;
  const closeCameraButton = document.getElementById("btnCamClose");
  if (closeCameraButton) {
    closeCameraButton.disabled = cameraLocked;
    closeCameraButton.title = cameraLocked
      ? "Preset đối chiếu Corona dùng góc camera cố định."
      : "Góc Cận Cảnh Quả Cầu";
  }
  if ((options.resetCamera !== false || cameraLocked) && mat3dSceneState.camera && mat3dSceneState.controls) {
    mat3dSceneState.cameraCustomized = false;
    mat3dSceneState.camera.fov = Number(cameraPreset.fov || 32);
    mat3dSceneState.camera.position.fromArray(cameraPreset.position || [0, 1.25, 2.15]);
    mat3dSceneState.camera.updateProjectionMatrix();
    mat3dSceneState.controls.target.fromArray(cameraPreset.target || [0, 1.22, 0]);
    mat3dSceneState.controls.update();
    const container = document.getElementById("mat3dCanvasContainer");
    const aspect = container?.clientWidth && container?.clientHeight
      ? container.clientWidth / container.clientHeight
      : mat3dSceneState.camera.aspect;
    applyMaterialSceneCameraFit(nextSpec, aspect);
    saveMaterialSceneCamera();
  }
  alignSphereUvPolesToView();
  updateMatUV();
  if (mat3dSceneState.keyLight) {
    mat3dSceneState.keyLight.position.fromArray(nextSpec.lights?.key_position || [2.8, 3.8, 2.8]);
    mat3dSceneState.keyLight.target.position.fromArray(nextSpec.lights?.key_target || [0, 1.2, 0]);
  }
  if (mat3dSceneState.fillLight) {
    mat3dSceneState.fillLight.position.fromArray(nextSpec.lights?.fill_position || [-2.8, 2.7, 2.2]);
    mat3dSceneState.fillLight.target.position.fromArray(nextSpec.lights?.fill_target || [0, 1.2, 0]);
    mat3dSceneState.fillLight.intensity = 0.35 * Math.max(0, Number(nextSpec.lights?.fill_power ?? 450)) / 450;
  }
  if (mat3dSceneState.lightsGroup) {
    const referenceAngle = Number(nextSpec.lights?.reference_angle_degrees ?? MATERIAL_STUDIO_LIGHT_REFERENCE_ANGLE);
    mat3dSceneState.lightsGroup.rotation.y = ((mat3dSceneState.realtimeEngine.lightAngle - referenceAngle) * Math.PI) / 180;
  }
  syncWoodCornerRoomMaterials();

  const pathTracer = mat3dSceneState.realtimeEngine.pathTracer;
  if (pathTracer) {
    pathTracer.updateScenePreset(nextSpec);
    pathTracer.updateCamera(pathTracerCameraState());
    pathTracer.updateLighting(mat3dSceneState.realtimeEngine.lightAngle, mat3dSceneState.realtimeEngine.currentEnvPreset);
    if (mat3dSceneState.realtimeEngine.enabled) void pathTracer.updateMaterial(getPathTracerMaterialConfig());
  }
  if (changed) {
    interruptCyclesPreviewForCamera();
    materialCyclesPreviewState.cameraInteracting = false;
    if (materialCyclesPreviewState.image) materialCyclesPreviewState.image.hidden = true;
  }
  resetRealtimePass();
  if (changed) queueAccurateMaterialPreview(350);
  return true;
}

function changeMatScenePreset(presetId) {
  if (!setMatScenePreset(presetId)) {
    const selector = document.getElementById("selMatScenePreset");
    if (selector) selector.value = mat3dSceneState.scenePreset;
    return;
  }
  const label = getMaterialScenePresetSpec(presetId)?.label || presetId;
  showToast(`Đã chuyển sang cảnh ${label}.`);
}

function changeMaterialPreviewQuality(profile) {
  if (!materialScenePresetManifest?.quality_profiles?.[profile]) {
    const select = document.getElementById("selMaterialPreviewQuality");
    if (select) select.value = mat3dSceneState.previewQuality;
    showToast("⚠️ Chất lượng preview không hợp lệ.");
    return;
  }
  mat3dSceneState.previewQuality = profile;
  try { localStorage.setItem("upgrade4k.materialStudio.previewQuality.v1", profile); } catch (_) {}
  if (mat3dSceneState.realtimeEngine.enabled) resetRealtimePass();
  showToast(`Ảnh preview sau khi dừng chỉnh: ${profile === "fast" ? "Nhanh" : profile === "detail" ? "Chi tiết" : "Cân bằng"}.`);
}

// Cập nhật thông báo Live HUD Realtime Engine
function updateRealtimeHUD(statusText, isDone = false) {
  const hudBox = document.getElementById("matRealtimeHUD");
  if (!hudBox) return;
  if (!mat3dSceneState.realtimeEngine || !mat3dSceneState.realtimeEngine.enabled) {
    hudBox.style.display = "none";
    return;
  }
  hudBox.style.display = "flex";
  const txt = document.getElementById("rtStatusText");
  const dot = document.getElementById("rtPulseDot");
  if (txt) txt.textContent = statusText;
  if (dot) {
    dot.className = isDone ? "rt-pulse-dot idle" : "rt-pulse-dot";
  }
}

// Reset vòng lặp tính toán Realtime
function loadMaterialPathTracerRuntime() {
  if (window.MaterialPathTracerRuntime?.create) return Promise.resolve(window.MaterialPathTracerRuntime);
  const rt = mat3dSceneState.realtimeEngine;
  if (rt.pathTracerRuntimePromise) return rt.pathTracerRuntimePromise;

  rt.pathTracerRuntimePromise = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "/static/libs/material-pathtracer-runtime.js?v=20261018.3";
    script.async = true;
    script.onload = () => window.MaterialPathTracerRuntime?.create
      ? resolve(window.MaterialPathTracerRuntime)
      : reject(new Error("Không khởi tạo được thư viện GPU path tracing."));
    script.onerror = () => reject(new Error("Không tải được thư viện GPU path tracing portable."));
    document.head.appendChild(script);
  }).catch(error => {
    rt.pathTracerRuntimePromise = null;
    throw error;
  });
  return rt.pathTracerRuntimePromise;
}

function getPathTracerMaterialConfig() {
  const active = studioMatState.materials[studioMatState.activeIdx];
  const makeUrl = (map, dataMap = false, lossless = false) => {
    if (!map?.path) return null;
    const query = new URLSearchParams({ path: map.path, max_size: "4096" });
    if (dataMap) query.set("data_map", "1");
    if (lossless) query.set("lossless", "1");
    return `/api/material/preview-texture?${query.toString()}`;
  };

  if (active) {
    const surface = resolveMaterialSurface(active);
    const heightMap = surface.maps.height.enabled ? surface.maps.height.asset : null;
    const normalMap = surface.maps.normal.enabled ? surface.maps.normal.asset : null;
    const noiseMap = surface.maps.noise.enabled ? surface.maps.noise.asset : null;
    return {
      model: active.params?.corona_model || "physical",
      params: {
        ...(active.params || {}),
        bump: Number(active.params?.bump ?? 0.35),
        height_amount: surface.height_amount,
        normal_strength: surface.normal_strength,
        bump_distance_mm: surface.height_distance_mm,
      },
      baseColorUrl: makeUrl(surface.maps.base_color.asset, false, true) || mat3dSceneState.currentImageUrl,
      bumpUrl: makeUrl(heightMap, true),
      bumpKind: "height",
      normalUrl: makeUrl(normalMap, true),
      noiseUrl: makeUrl(noiseMap, true),
      noiseKind: noiseMap?.map_kind || "scalar"
    };
  }

  const params = mat3dSceneState.params || {};
  return {
    model: "physical",
    params: {
      level: params.level,
      roughness: params.roughness,
      bump: params.bumpAmount,
      bump_distance_mm: materialBumpDistanceMillimeters(params),
      ior: params.ior,
      metalness: params.metalness,
      clearcoat: params.clearcoat,
      texture_scale: params.textureScale,
      refract_amount: params.transmission || 0,
      noise_target: "none"
    },
    baseColorUrl: mat3dSceneState.currentImageUrl,
    bumpUrl: null,
    bumpKind: "height",
    normalUrl: null,
    noiseUrl: null,
    noiseKind: "scalar"
  };
}

function pathTracerCameraState(aspect = null) {
  const camera = mat3dSceneState.camera;
  if (!camera) return null;
  const targetAspect = Math.max(0.25, Math.min(4, Number(aspect) || camera.aspect || 1));
  const state = {
    position: camera.position.toArray(),
    quaternion: camera.quaternion.toArray(),
    fov: camera.fov,
    aspect: targetAspect,
    near: camera.near,
    far: camera.far
  };
  if (!mat3dSceneState.cameraCustomized) {
    const pose = fitMaterialSceneCameraPose(mat3dSceneState.sceneSpec, targetAspect, {
      position: state.position,
      target: mat3dSceneState.controls?.target?.toArray?.() || mat3dSceneState.sceneSpec?.camera?.target,
      fov: state.fov
    });
    if (pose) state.position = pose.position;
  }
  return state;
}

function schedulePathTracerMaterialUpdate(delayMs = 140) {
  const rt = mat3dSceneState.realtimeEngine;
  if (!rt.enabled || !rt.pathTracer) return;
  if (rt.pathTracerUpdateTimer) clearTimeout(rt.pathTracerUpdateTimer);
  rt.pathTracerUpdateTimer = setTimeout(async () => {
    rt.pathTracerUpdateTimer = null;
    if (!rt.enabled || !rt.pathTracer) return;
    try {
      const warnings = await rt.pathTracer.updateMaterial(getPathTracerMaterialConfig());
      if (warnings.length) showToast(warnings[0]);
      updateRealtimeHUD("GPU path tracing • đang tích lũy mẫu", false);
    } catch (error) {
      console.error("Không cập nhật được vật liệu path tracing:", error);
      showToast("⚠️ Không cập nhật được vật liệu path tracing; raster preview vẫn dùng được.");
    }
  }, delayMs);
}

function schedulePathTracerLightingUpdate(delayMs = 100) {
  const rt = mat3dSceneState.realtimeEngine;
  if (!rt.enabled || !rt.pathTracer) return;
  if (rt.pathTracerLightingTimer) clearTimeout(rt.pathTracerLightingTimer);
  rt.pathTracerLightingTimer = setTimeout(() => {
    rt.pathTracerLightingTimer = null;
    if (rt.enabled && rt.pathTracer) rt.pathTracer.updateLighting(rt.lightAngle, rt.currentEnvPreset);
  }, delayMs);
}

async function enableMaterialPathTracing() {
  const rt = mat3dSceneState.realtimeEngine;
  const activationToken = ++rt.pathTracerActivationToken;
  const canvas = mat3dSceneState.pathTracerCanvas;
  const loaderText = document.getElementById("lblCanvasLoaderText");
  if (!canvas || !mat3dSceneState.renderer) return;
  canvas.style.display = "block";
  if (loaderText) loaderText.textContent = "Đang khởi tạo GPU path tracer và nạp map vật liệu...";

  try {
    const runtime = await loadMaterialPathTracerRuntime();
    if (!rt.enabled || activationToken !== rt.pathTracerActivationToken) return;
    if (!rt.pathTracer) {
      rt.pathTracer = runtime.create(canvas, mat3dSceneState.activeModelType || "sphere", mat3dSceneState.sceneSpec);
      mat3dSceneState.renderer.domElement.style.visibility = "hidden";
      const width = canvas.clientWidth || canvas.parentElement?.clientWidth || 800;
      const height = canvas.clientHeight || canvas.parentElement?.clientHeight || 580;
      rt.pathTracer.resize(width, height);
    }

    rt.pathTracer.updateCamera(pathTracerCameraState());
    rt.pathTracer.updateLighting(rt.lightAngle, rt.currentEnvPreset);
    const warnings = await rt.pathTracer.updateMaterial(getPathTracerMaterialConfig());
    if (!rt.enabled || activationToken !== rt.pathTracerActivationToken) return;
    if (warnings.length) showToast(warnings[0]);
    if (loaderText) loaderText.textContent = "Đang biên dịch shader GPU path tracing...";
    updateRealtimeHUD("GPU path tracing • đang biên dịch / tích lũy mẫu", false);
    if (loaderText) loaderText.textContent = "Đang tải phòng 3D & vật liệu...";
    if (rt.turntable) {
      rt.turntable = false;
      document.getElementById("btnToggleTurntable")?.classList.remove("active");
      showToast("Xoay tự động đã tạm dừng trong chế độ path tracing để tránh làm sai ảnh tích lũy.");
    }
    queueAccurateMaterialPreview(900);
  } catch (error) {
    if (activationToken !== rt.pathTracerActivationToken) return;
    console.error("GPU path tracing không khởi động được:", error);
    rt.enabled = false;
    rt.pathTracerActivationToken += 1;
    canvas.style.display = "none";
    mat3dSceneState.renderer.domElement.style.visibility = "visible";
    document.getElementById("btnToggleRealtime")?.classList.remove("active");
    const engine = document.getElementById("hudEngineVal");
    if (engine) engine.textContent = "Preview (WebGL Raster)";
    applyRealtimeEngineSettings(false);
    updateRealtimeHUD("GPU path tracing không khả dụng • WebGL raster preview", true);
    showToast(`❌ ${error.message || "GPU path tracing không khả dụng trên trình duyệt/GPU này."}`);
  }
}

function resetRealtimePass() {
  syncWoodCornerRoomMaterials();
  const rt = mat3dSceneState.realtimeEngine;
  if (mat3dSceneState.camera) mat3dSceneState.camera.clearViewOffset();
  if (rt.pathTracer) rt.pathTracer.reset();
  schedulePathTracerMaterialUpdate();
  queueAccurateMaterialPreview();
  if (rt.enabled) updateRealtimeHUD("GPU path tracing • đang tích lũy lại mẫu", false);
}

// 1. Tạo Texture Contact Shadow (Ambient Occlusion giả lập tiếp xúc chân thực dưới đáy quả cầu)
function createContactShadowTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext("2d");

  const gradient = ctx.createRadialGradient(128, 128, 0, 128, 128, 128);
  gradient.addColorStop(0, "rgba(0, 0, 0, 0.96)");
  gradient.addColorStop(0.18, "rgba(8, 12, 22, 0.85)");
  gradient.addColorStop(0.42, "rgba(18, 24, 36, 0.45)");
  gradient.addColorStop(0.72, "rgba(28, 35, 48, 0.12)");
  gradient.addColorStop(1, "rgba(0, 0, 0, 0)");

  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 256, 256);

  const texture = new THREE.CanvasTexture(canvas);
  return texture;
}

// 2. Loại bỏ lớp giả lập 2D noise overlay để đảm bảo độ sắc nét 100% của texture vật liệu
function initRtNoiseCanvas() {
  // Đã gỡ bỏ 2D noise overlay nhân tạo
}

// 3. Cập nhật trạng thái khử nhiễu
function updateRtNoisePass(pass, maxPasses) {
  // Không cần 2D noise overlay
}

// 4. Apply WebGL raster preview quality settings.
function applyRealtimeEngineSettings(enabled) {
  const { renderer, keyLight, fillLight, ambientLight, contactShadowMesh, sphereMaterial } = mat3dSceneState;
  if (!renderer) return;
  const fillPower = Math.max(0, Number(mat3dSceneState.sceneSpec?.lights?.fill_power ?? 450));
  const fillScale = fillPower / 450;

  if (enabled) {
    // PBR preview quality mode uses WebGL rasterization, not path tracing.
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.needsUpdate = true;
    if (keyLight) {
      keyLight.intensity = 1.75; // Cường độ nắng chân thực cân bằng, bảo toàn chi tiết không bị cháy sáng
      keyLight.shadow.radius = 4.0; // Tán xạ bóng đổ siêu mềm mại tự nhiên (soft penumbra)
      keyLight.shadow.bias = -0.00005;
      keyLight.shadow.normalBias = 0.035; // Triệt tiêu hoàn toàn shadow acne
    }
    // Fill lights improve the raster preview; they are not indirect light bounces.
    if (fillLight) fillLight.intensity = 0.50 * fillScale;
    if (ambientLight) ambientLight.intensity = 0.40;

    // Soft contact decal for the raster preview; not geometric ambient occlusion.
    if (contactShadowMesh) {
      contactShadowMesh.material.opacity = 0.85;
    }

    // Tone mapping for the preview viewport.
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;

    // Tăng cường phản xạ HDR bề mặt quả cầu PBR sắc nét, không gắt
    if (sphereMaterial) {
      sphereMaterial.envMapIntensity = 1.45;
      sphereMaterial.needsUpdate = true;
    }
  } else {
    // === CHẾ ĐỘ PREVIEW THƯỜNG (VIEWPORT TIÊU CHUẨN 60FPS) ===
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.shadowMap.needsUpdate = true;
    if (keyLight) {
      keyLight.intensity = 1.35;
      keyLight.shadow.radius = 1.0;
      keyLight.shadow.bias = -0.00005;
      keyLight.shadow.normalBias = 0.035;
    }
    if (fillLight) fillLight.intensity = 0.35 * fillScale;
    if (ambientLight) ambientLight.intensity = 0.32;

    if (contactShadowMesh) {
      contactShadowMesh.material.opacity = 0.20;
    }

    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.0;

    if (sphereMaterial) {
      sphereMaterial.envMapIntensity = 1.15;
      sphereMaterial.needsUpdate = true;
    }
  }

  // Ép buộc cập nhật lại shader vật liệu trong phòng để nhận shadow map mới
  if (mat3dSceneState.floorMesh) mat3dSceneState.floorMesh.material.needsUpdate = true;
  if (mat3dSceneState.wallMesh) mat3dSceneState.wallMesh.material.needsUpdate = true;
  if (mat3dSceneState.tableMaterial) mat3dSceneState.tableMaterial.needsUpdate = true;

  resetRealtimePass();
}

// Bật / Tắt Bộ Render Realtime
function toggleRealtimeRender(skipPreviewShutdown = false) {
  const rt = mat3dSceneState.realtimeEngine;
  if (!rt.enabled && mat3dSceneState.activeModelType === "product_ring") {
    showToast("🪵 GPU path tracing realtime chưa hỗ trợ vỏ vòng; hãy dùng Cycles preview hoặc chọn quả cầu.");
    return;
  }
  if (materialCyclesPreviewState.manualRenderActive && !skipPreviewShutdown) {
    showToast("⏳ Chờ render vật liệu hiện tại kết thúc rồi hãy đổi chế độ preview.");
    return;
  }
  const wasCyclesSuspended = !skipPreviewShutdown && materialCyclesPreviewState.suspended;
  if (!skipPreviewShutdown) stopAutomaticMaterialPreview();
  rt.enabled = !rt.enabled;
  rt.pathTracerActivationToken += 1;
  const btn = document.getElementById("btnToggleRealtime");
  if (btn) btn.classList.toggle("active", rt.enabled);

  const hudEngine = document.getElementById("hudEngineVal");
  if (hudEngine) {
    hudEngine.textContent = rt.enabled ? "GPU Path Tracing" : "Preview (WebGL Raster)";
    hudEngine.style.color = rt.enabled ? "#10b981" : "#94a3b8";
  }

  const hudBox = document.getElementById("matRealtimeHUD");
  if (hudBox) {
    hudBox.style.display = rt.enabled ? "flex" : "none";
  }

  applyRealtimeEngineSettings(rt.enabled);
  if (rt.enabled) {
    enableMaterialPathTracing();
    showToast("✨ Đang khởi động GPU path tracing. Mẫu ảnh sẽ hội tụ dần trong viewport.");
  } else {
    if (rt.pathTracerUpdateTimer) clearTimeout(rt.pathTracerUpdateTimer);
    if (rt.pathTracerLightingTimer) clearTimeout(rt.pathTracerLightingTimer);
    if (mat3dSceneState.pathTracerCanvas) mat3dSceneState.pathTracerCanvas.style.display = "none";
    if (mat3dSceneState.renderer?.domElement) mat3dSceneState.renderer.domElement.style.visibility = "visible";
    showToast("⏸️ Đã chuyển về raster preview tiêu chuẩn.");
  }
  if (wasCyclesSuspended) {
    materialCyclesPreviewState.restoring = true;
    restoreMaterialPreviewGpuResources();
    materialCyclesPreviewState.restoring = false;
  }
}

// Bật / Tắt Turntable Xoay Tự Động 360°
function toggleTurntable() {
  const rt = mat3dSceneState.realtimeEngine;
  if (rt.enabled) {
    rt.turntable = false;
    document.getElementById("btnToggleTurntable")?.classList.remove("active");
    showToast("Xoay tự động tạm dừng khi GPU path tracing đang tích lũy mẫu.");
    return;
  }
  rt.turntable = !rt.turntable;
  const btn = document.getElementById("btnToggleTurntable");
  if (btn) btn.classList.toggle("active", rt.turntable);
  resetRealtimePass();
}

// Đổi Preset Ánh Sáng Phòng Kiến Trúc (Nắng Cửa Sổ, Tự Nhiên Dịu, Hoàng Hôn/Đêm)
function changeStudioEnvPreset(preset) {
  mat3dSceneState.realtimeEngine.currentEnvPreset = preset;
  window.MaterialRenderSettings?.applyEnvironmentPalette(preset);
  if (mat3dSceneState.renderer) {
    createStudioEnvironmentMap(mat3dSceneState.renderer, preset);
  }
  // Cân chỉnh tone màu ánh sáng nắng và fill
  if (mat3dSceneState.keyLight) {
    if (preset === "dark_luxury") {
      mat3dSceneState.keyLight.color.setHex(0xe0e7ff);
      mat3dSceneState.keyLight.intensity = 1.2;
    } else if (preset === "softbox_clean") {
      mat3dSceneState.keyLight.color.setHex(0xf8fafc);
      mat3dSceneState.keyLight.intensity = 1.45;
    } else { // window_sun
      mat3dSceneState.keyLight.color.setHex(0xfff7ed);
      mat3dSceneState.keyLight.intensity = 1.75;
    }
  }
  if (mat3dSceneState.realtimeEngine.pathTracer) {
    mat3dSceneState.realtimeEngine.pathTracer.updateLighting(
      mat3dSceneState.realtimeEngine.lightAngle,
      preset
    );
  }
  resetRealtimePass();
  const label = preset === "dark_luxury" ? "Hoàng Hôn / Ban Đêm" : preset === "softbox_clean" ? "Ánh Sáng Tự Nhiên Dịu" : "Nắng Qua Cửa Sổ (Corona)";
  const icon = preset === "dark_luxury" ? "🌙" : preset === "softbox_clean" ? "🌤️" : "☀️";
  const btnEnv = document.getElementById("btnEnvCycle");
  if (btnEnv) {
    btnEnv.innerHTML = icon;
    btnEnv.title = `Môi trường: ${label} (Bấm để đổi)`;
  }
  const sel = document.getElementById("selStudioEnv");
  if (sel) sel.value = preset;
  showToast(`💡 Đã chuyển môi trường: ${label}`);
}

// Bấm icon đổi xoay vòng các môi trường ánh sáng phòng
function cycleStudioEnvPreset() {
  const presets = [
    { id: "window_sun", label: "Nắng Qua Cửa Sổ (Corona)" },
    { id: "softbox_clean", label: "Ánh Sáng Tự Nhiên Dịu" },
    { id: "dark_luxury", label: "Hoàng Hôn / Ban Đêm" }
  ];
  const cur = (mat3dSceneState.realtimeEngine && mat3dSceneState.realtimeEngine.currentEnvPreset) || "window_sun";
  let nextIdx = (presets.findIndex(p => p.id === cur) + 1) % presets.length;
  changeStudioEnvPreset(presets[nextIdx].id);
}

// Tùy chỉnh Ánh Sáng 1 Bên (Side Light Presets: Left / Right / Front / Back)
function setStudioSideLight(side) {
  let angle = 75;
  if (side === "left") angle = 285;
  else if (side === "right") angle = 75;
  else if (side === "front") angle = 0;
  else if (side === "back") angle = 180;

  const slider = document.getElementById("vpSliderLight");
  if (slider) slider.value = angle;
  handleStudioLightSlider(angle);

  const sideName = side === "left" ? "Nắng qua cửa sổ (Bên Trái)" : "Ánh sáng bên Phải";
  showToast(`💡 Đã chuyển hướng sáng: ${sideName}`);
}

// Xoay dàn đèn Studio 360° độc lập với camera & nhận diện góc chiếu 1 bên
function handleStudioLightSlider(val) {
  const deg = parseFloat(val) || 0;
  mat3dSceneState.realtimeEngine.lightAngle = deg;

  let labelText = `${deg}°`;
  if (deg >= 250 && deg <= 315) labelText = `Trái (${deg}°)`;
  else if (deg >= 45 && deg <= 110) labelText = `Phải (${deg}°)`;
  else if (deg >= 340 || deg <= 20) labelText = `Trước (${deg}°)`;
  else if (deg >= 160 && deg <= 200) labelText = `Sau (${deg}°)`;

  const lbl = document.getElementById("vpSliderLightVal");
  if (lbl) lbl.textContent = labelText;

  const referenceAngle = Number(mat3dSceneState.sceneSpec?.lights?.reference_angle_degrees ?? MATERIAL_STUDIO_LIGHT_REFERENCE_ANGLE);
  if (mat3dSceneState.lightsGroup) mat3dSceneState.lightsGroup.rotation.y = ((deg - referenceAngle) * Math.PI) / 180;
  schedulePathTracerLightingUpdate();

  // Cập nhật trạng thái nút bấm nhanh Chiếu Trái / Chiếu Phải
  const btnLeft = document.getElementById("btnSideLightLeft");
  const btnRight = document.getElementById("btnSideLightRight");
  if (btnLeft) btnLeft.classList.toggle("active", deg >= 250 && deg <= 315);
  if (btnRight) btnRight.classList.toggle("active", deg >= 45 && deg <= 110);

  resetRealtimePass();
}

function releaseMaterialPreviewGpuResources(preserveRealtimeMode = false) {
  const rt = mat3dSceneState.realtimeEngine;
  if (!rt) return;
  if (rt.enabled && !preserveRealtimeMode) toggleRealtimeRender(true);
  if (preserveRealtimeMode) {
    rt.pathTracerActivationToken += 1;
    if (rt.pathTracerUpdateTimer) clearTimeout(rt.pathTracerUpdateTimer);
    if (rt.pathTracerLightingTimer) clearTimeout(rt.pathTracerLightingTimer);
    rt.pathTracerUpdateTimer = null;
    rt.pathTracerLightingTimer = null;
  }
  rt.accuratePreviewActive = preserveRealtimeMode;
  rt.suspendForFinalRender = !preserveRealtimeMode;
  if (rt.pathTracerUpdateTimer) clearTimeout(rt.pathTracerUpdateTimer);
  if (rt.pathTracerLightingTimer) clearTimeout(rt.pathTracerLightingTimer);
  rt.pathTracerUpdateTimer = null;
  rt.pathTracerLightingTimer = null;

  const pathTracer = rt.pathTracer;
  rt.pathTracer = null;
  if (pathTracer) {
    try {
      pathTracer.dispose();
    } catch (error) {
      console.warn("Không thể giải phóng hoàn toàn tài nguyên GPU của preview:", error);
    }
  }

  const textures = new Set();
  const scene = mat3dSceneState.scene;
  if (scene?.traverse) {
    scene.traverse(object => {
      const materials = Array.isArray(object.material) ? object.material : [object.material];
      materials.forEach(material => {
        if (!material) return;
        Object.keys(material).forEach(key => {
          const value = material[key];
          if (value?.isTexture) {
            if (value !== mat3dSceneState.envTexture) textures.add(value);
            material[key] = null;
            material.needsUpdate = true;
          }
        });
      });
    });
  }
  textures.forEach(texture => {
    try {
      texture.dispose();
    } catch (error) {
      console.warn("Không thể giải phóng texture preview:", error);
    }
  });
  if (mat3dSceneState.envRenderTarget) {
    try {
      mat3dSceneState.envRenderTarget.dispose();
    } catch (error) {
      console.warn("Không thể giải phóng HDRI preview:", error);
    }
  } else if (mat3dSceneState.envTexture) {
    mat3dSceneState.envTexture.dispose();
  }
  if (scene) scene.environment = null;
  mat3dSceneState.envRenderTarget = null;
  mat3dSceneState.envTexture = null;
  mat3dSceneState.currentTexture = null;
  mat3dSceneState.currentNormalMap = null;
  mat3dSceneState.currentBumpMap = null;
  mat3dSceneState.currentNoiseMap = null;
  if (mat3dSceneState.pathTracerCanvas) mat3dSceneState.pathTracerCanvas.style.display = "none";
  if (mat3dSceneState.renderer?.domElement) mat3dSceneState.renderer.domElement.style.visibility = "visible";

  // During automatic Cycles refinement, keep the lightweight raster scene and its
  // textures alive so edits remain visible while the GPU render is in progress.
  if (preserveRealtimeMode) return;
}

function restoreMaterialPreviewGpuResources() {
  const rt = mat3dSceneState.realtimeEngine;
  if (!rt) return;
  rt.suspendForFinalRender = false;
  rt.accuratePreviewActive = false;
  if (mat3dSceneState.renderer && mat3dSceneState.scene) {
    createStudioEnvironmentMap(mat3dSceneState.renderer, rt.currentEnvPreset || "window_sun");
    if (studioMatState.activeIdx >= 0 && studioMatState.materials[studioMatState.activeIdx]) {
      previewMaterialIn3D(studioMatState.activeIdx);
    } else {
      mat3dSceneState.renderer.render(mat3dSceneState.scene, mat3dSceneState.camera);
    }
  }
}

let activeMaterialRenderJobId = null;
let materialRenderSettingsMode = "single";
let activeMaterialRenderEngine = "cycles";
let materialRenderEngineAvailability = null;
const materialCyclesPreviewState = {
  sessionId: (() => {
    if (window.crypto?.getRandomValues) {
      return Array.from(window.crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
    }
    return Array.from({ length: 16 }, () => Math.floor(Math.random() * 256).toString(16).padStart(2, "0")).join("");
  })(),
  revision: 0,
  runToken: 0,
  timer: null,
  previewRequested: false,
  jobId: null,
  jobKey: null,
  launchKey: null,
  loadedKey: null,
  cameraInteracting: false,
  suspended: false,
  wasPathTracing: false,
  restoring: false,
  manualRenderActive: false,
  resumeAfterCancel: false,
  inflightToken: null,
  image: null,
  status: null
};

function setMaterialCyclesPreviewStatus(message, visible = true) {
  const state = materialCyclesPreviewState;
  if (!state.status) state.status = document.getElementById("matCyclesPreviewStatus");
  if (state.status) {
    state.status.textContent = message;
    state.status.hidden = !visible;
  }
  updateMaterialPreviewEngineLabel();
}

function updateMaterialPreviewEngineLabel() {
  const engine = document.getElementById("hudEngineVal");
  if (!engine) return;
  const state = materialCyclesPreviewState;
  const cyclesVisible = Boolean(state.image && !state.image.hidden && state.image.complete && state.image.naturalWidth > 0);
  engine.textContent = cyclesVisible ? "Cycles Preview" : "Quả cầu vật liệu thường";
  engine.style.color = cyclesVisible ? "#10b981" : "#94a3b8";
}

function currentMaterialCyclesPreviewSnapshot() {
  const activeIndex = studioMatState.activeIdx;
  const source = studioMatState.materials[activeIndex];
  const container = document.getElementById("mat3dCanvasContainer");
  if (!source || !container || !mat3dSceneState.camera) return null;
  const material = JSON.parse(JSON.stringify(source));
  if (!material.bump?.path && studioMatState.sharedBump?.path) {
    material.bump = JSON.parse(JSON.stringify(studioMatState.sharedBump));
  }
  if (!material.surface && window.MaterialSurfaceState) {
    material.surface = window.MaterialSurfaceState.serializeSurface(
      window.MaterialSurfaceState.resolveSurface(material, studioMatState.sharedBump || null)
    );
  }
  const rect = container.getBoundingClientRect();
  const aspect = Math.max(0.25, Math.min(4, rect.width / Math.max(1, rect.height)));
  const cameraState = pathTracerCameraState(aspect);
  if (!cameraState) return null;
  const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
  const qualityProfile = mat3dSceneState.previewQuality || "balanced";
  const profileSettings = materialScenePresetManifest?.quality_profiles?.[qualityProfile]
    || materialScenePresetManifest?.quality_profiles?.balanced
    || { max_edge: 1920, max_samples: 256 };
  const longEdge = Math.min(
    Number(profileSettings.max_edge) || 1920,
    Math.max(1280, Math.round(Math.max(rect.width, rect.height) * pixelRatio))
  );
  const width = Math.max(256, Math.round(aspect >= 1 ? longEdge : longEdge * aspect));
  const height = Math.max(256, Math.round(aspect >= 1 ? longEdge / aspect : longEdge));
  cameraState.aspect = width / height;
  const snapshot = {
    kind: "preview",
    material,
    preview_model: mat3dSceneState.activeModelType || mat3dSceneState.sceneSpec?.model || "sphere",
    scene_preset: mat3dSceneState.scenePreset || "wood_product_v1",
    width,
    height,
    samples: Number(profileSettings.max_samples) || 256,
    preview_quality_profile: qualityProfile,
    denoise: true,
    camera_state: cameraState,
    light_angle: mat3dSceneState.realtimeEngine.lightAngle,
    environment_preset: mat3dSceneState.realtimeEngine.currentEnvPreset || "window_sun",
    render_settings: window.MaterialRenderSettings?.get()
  };
  return { snapshot, key: JSON.stringify(snapshot) };
}

function cancelMaterialCyclesPreviewJob() {
  const state = materialCyclesPreviewState;
  const jobId = state.jobId;
  state.jobId = null;
  state.jobKey = null;
  if (jobId) {
    fetch(`/api/material/render-jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" }).catch(() => {});
  }
}

function restoreRealtimeAfterCancelledCyclesPreview() {
  const state = materialCyclesPreviewState;
  if (!state.suspended) return;
  const rt = mat3dSceneState.realtimeEngine;
  state.restoring = true;
  restoreMaterialPreviewGpuResources();
  if (state.wasPathTracing && rt?.enabled) void enableMaterialPathTracing();
  state.restoring = false;
  state.suspended = false;
  state.wasPathTracing = false;
  state.resumeAfterCancel = false;
}

function interruptCyclesPreviewForCamera() {
  const state = materialCyclesPreviewState;
  state.cameraInteracting = true;
  if (state.timer) clearTimeout(state.timer);
  state.timer = null;
  state.runToken += 1;
  state.launchKey = null;
  cancelMaterialCyclesPreviewJob();
  if (state.image) state.image.hidden = true;
  setMaterialCyclesPreviewStatus("", false);
  if (state.suspended) {
    state.resumeAfterCancel = true;
    if (!state.inflightToken) restoreRealtimeAfterCancelledCyclesPreview();
  }
}

function stopAutomaticMaterialPreview({ manualRender = false } = {}) {
  const state = materialCyclesPreviewState;
  if (state.timer) clearTimeout(state.timer);
  state.timer = null;
  state.runToken += 1;
  state.launchKey = null;
  cancelMaterialCyclesPreviewJob();
  state.cameraInteracting = false;
  state.manualRenderActive = manualRender;
  if (state.image) state.image.hidden = true;
  setMaterialCyclesPreviewStatus("Đang cập nhật ảnh preview...", false);
  const rt = mat3dSceneState.realtimeEngine;
  if (rt) {
    rt.suspendForFinalRender = false;
    rt.accuratePreviewActive = false;
  }
  state.suspended = false;
  state.wasPathTracing = false;
  state.resumeAfterCancel = false;
  if (rt?.pathTracer) rt.pathTracer.pausePathTracing = false;
}

function syncMaterialCyclesPreviewButton() {
  const button = document.getElementById("btnToggleCyclesPreview");
  if (!button) return;
  const enabled = materialCyclesPreviewState.previewRequested;
  const icon = button.querySelector("[data-preview-icon]");
  const label = button.querySelector("[data-preview-label]");
  button.classList.toggle("active", enabled);
  button.setAttribute("aria-pressed", String(enabled));
  if (icon) icon.textContent = enabled ? "◉" : "▶";
  if (label) label.textContent = enabled ? "Quả cầu" : "Preview";
  button.title = enabled
    ? "Quay về quả cầu vật liệu thường"
    : "Bật Cycles preview; ảnh chỉ render sau khi nhấn nút này";
  button.setAttribute("aria-label", enabled
    ? "Quay về quả cầu vật liệu thường"
    : "Render preview bằng Cycles");
}

function toggleMaterialCyclesPreview() {
  const state = materialCyclesPreviewState;
  const rt = mat3dSceneState.realtimeEngine;
  if (state.manualRenderActive) {
    showToast("⏳ Chờ render hiện tại kết thúc rồi hãy đổi Cycles preview.");
    return;
  }

  if (state.previewRequested) {
    const wasSuspended = state.suspended;
    const wasPathTracing = state.wasPathTracing;
    stopAutomaticMaterialPreview();
    state.previewRequested = false;
    syncMaterialCyclesPreviewButton();
    if (wasSuspended) {
      state.restoring = true;
      restoreMaterialPreviewGpuResources();
      if (wasPathTracing && rt?.enabled) void enableMaterialPathTracing();
      state.suspended = false;
      state.wasPathTracing = false;
      state.resumeAfterCancel = false;
      state.restoring = false;
    }
    setMaterialCyclesPreviewStatus("", false);
    showToast("⏸️ Đã quay về quả cầu vật liệu thường.");
    return;
  }

  if (!currentMaterialCyclesPreviewSnapshot()) {
    showToast("⚠️ Hãy chọn vật liệu và đợi preview 3D khởi tạo xong.");
    return;
  }
  state.previewRequested = true;
  syncMaterialCyclesPreviewButton();
  queueAccurateMaterialPreview(100);
}

window.addEventListener("pagehide", () => stopAutomaticMaterialPreview());

function queueAccurateMaterialPreview(delayMs = 650) {
  const state = materialCyclesPreviewState;
  const rt = mat3dSceneState.realtimeEngine;
  if (!state.previewRequested || state.manualRenderActive || state.restoring || state.cameraInteracting || !rt) return;
  const current = currentMaterialCyclesPreviewSnapshot();
  if (!current) return;

  if (state.jobId && state.jobKey !== current.key) cancelMaterialCyclesPreviewJob();
  if (state.launchKey && state.launchKey !== current.key) {
    state.runToken += 1;
    state.launchKey = null;
  }
  if (state.timer) clearTimeout(state.timer);
  state.timer = null;

  if (state.loadedKey === current.key && state.image?.complete && state.image.naturalWidth > 0) {
    if (state.suspended) {
      state.resumeAfterCancel = true;
      if (!state.inflightToken) restoreRealtimeAfterCancelledCyclesPreview();
    }
    state.image.hidden = false;
    state.image.style.display = "block";
    if (rt.pathTracer) rt.pathTracer.pausePathTracing = true;
    setMaterialCyclesPreviewStatus("Cycles • preview vật liệu đã khử nhiễu", true);
    return;
  }

  if (state.image) state.image.hidden = true;
  if (rt.pathTracer) rt.pathTracer.pausePathTracing = false;
  setMaterialCyclesPreviewStatus("Đang cập nhật ảnh chất lượng cao bằng Cycles...", true);
  if (state.timer) clearTimeout(state.timer);
  state.timer = setTimeout(() => {
    state.timer = null;
    void runAccurateMaterialPreview(current.snapshot, current.key);
  }, Math.max(100, delayMs));
}

async function runAccurateMaterialPreview(snapshot, key) {
  const state = materialCyclesPreviewState;
  const rt = mat3dSceneState.realtimeEngine;
  if (!state.previewRequested || state.manualRenderActive || state.cameraInteracting || !rt) return;
  const latest = currentMaterialCyclesPreviewSnapshot();
  if (!latest || latest.key !== key) {
    queueAccurateMaterialPreview();
    return;
  }
  const runToken = ++state.runToken;
  state.inflightToken = runToken;
  const revision = ++state.revision;
  state.launchKey = key;
  const payload = {
    ...snapshot,
    preview_session_id: state.sessionId,
    preview_revision: revision
  };
  const idempotencyKey = window.crypto?.randomUUID
    ? window.crypto.randomUUID()
    : `preview-${Date.now()}-${Math.random().toString(16).slice(2)}`;

  if (!state.suspended) {
    state.wasPathTracing = Boolean(rt.enabled);
    state.suspended = true;
    releaseMaterialPreviewGpuResources(true);
    updateRealtimeHUD("Cycles preview • đang render ảnh sạch", false);
  }

  let jobId = null;
  try {
    const response = await fetch("/api/material/render-jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload)
    });
    const created = await response.json().catch(() => ({}));
    if (!response.ok || !created.id) throw new Error(created.detail || "Không tạo được preview Cycles.");
    jobId = created.id;
    if (runToken !== state.runToken || state.launchKey !== key) {
      fetch(`/api/material/render-jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" }).catch(() => {});
      return;
    }
    state.jobId = jobId;
    state.jobKey = key;
    let job = created;
    while (!["completed", "failed", "cancelled"].includes(job.status)) {
      if (runToken !== state.runToken || state.launchKey !== key) {
        fetch(`/api/material/render-jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" }).catch(() => {});
        return;
      }
      const progress = job.progress || {};
      const sampleText = Number(progress.samples_total) > 0
        ? ` • ${Number(progress.samples) || 0}/${Number(progress.samples_total)} spp`
        : "";
      setMaterialCyclesPreviewStatus(`Đang hoàn thiện preview bằng Cycles${sampleText}...`, true);
      await new Promise(resolve => setTimeout(resolve, 450));
      const statusResponse = await fetch(`/api/material/render-jobs/${encodeURIComponent(jobId)}`, { cache: "no-store" });
      job = await statusResponse.json().catch(() => ({}));
      if (!statusResponse.ok) throw new Error(job.detail || "Không đọc được tiến độ preview Cycles.");
    }
    if (job.status === "failed") throw new Error(job.error || "Cycles preview thất bại.");
    if (job.status === "cancelled") return;
    const imageUrl = job.result?.image_url;
    if (!imageUrl) throw new Error("Cycles không trả ảnh preview.");
    if (runToken !== state.runToken || state.launchKey !== key) return;
    if (!state.image) state.image = document.getElementById("matCyclesPreviewImage");
    if (!state.image) throw new Error("Không tìm thấy lớp ảnh preview Cycles.");
    state.image.src = `${imageUrl}?revision=${revision}`;
    await state.image.decode();
    if (runToken !== state.runToken || state.launchKey !== key) return;
    state.loadedKey = key;
  } catch (error) {
    if (runToken === state.runToken) {
      console.warn("Cycles preview không hoàn tất:", error);
      const fallbackEngine = rt.enabled ? "GPU preview" : "WebGL Raster";
      setMaterialCyclesPreviewStatus(`Cycles preview lỗi • đang hiển thị ${fallbackEngine}`, true);
    }
  } finally {
    if (state.inflightToken === runToken) state.inflightToken = null;
    if (state.jobId === jobId) {
      state.jobId = null;
      state.jobKey = null;
    }
    if (state.resumeAfterCancel && state.suspended) {
      restoreRealtimeAfterCancelledCyclesPreview();
    } else if (runToken === state.runToken && !state.manualRenderActive) {
      state.restoring = true;
      if (state.suspended) {
        restoreMaterialPreviewGpuResources();
        if (state.wasPathTracing && !rt.enabled) toggleRealtimeRender(true);
        else if (state.wasPathTracing) void enableMaterialPathTracing();
        state.suspended = false;
      }
      state.restoring = false;
      state.launchKey = null;
      state.wasPathTracing = false;
      if (state.loadedKey === key && state.image?.naturalWidth > 0) {
        state.image.hidden = false;
        state.image.style.display = "block";
        if (rt.pathTracer) rt.pathTracer.pausePathTracing = true;
        setMaterialCyclesPreviewStatus("Cycles • preview vật liệu đã khử nhiễu", true);
      } else if (!state.loadedKey || state.loadedKey !== key) {
        setMaterialCyclesPreviewStatus("GPU preview realtime • đang tích lũy mẫu", false);
      }
    }
  }
}

function openMaterialRenderSettings(mode = "single") {
  const row = document.getElementById("vpRenderSettingsRow");
  if (!row) return;
  const title = document.getElementById("vpRenderSettingsTitle");
  const start = document.getElementById("btnStartMaterialRender");
  const selectedCount = studioMatState.materials.filter(material => material.selected).length;
  materialRenderSettingsMode = mode === "batch" ? "batch" : "single";
  row.hidden = false;
  updateMaterialRenderSettingsHeading();
  if (start) {
    start.textContent = materialRenderSettingsMode === "batch" ? `Render ${selectedCount} vật liệu` : "Render vật liệu";
    start.disabled = materialRenderSettingsMode === "batch" && selectedCount === 0;
  }
  const results = document.getElementById("materialRenderResultSummary");
  if (results) results.style.display = "none";
  updateMaterialRenderAspectControls();
  void refreshMaterialRenderEngines();
  if (materialRenderSettingsMode === "batch") {
    requestAnimationFrame(() => row.scrollIntoView({ behavior: "smooth", block: "center" }));
  }
}

function updateMaterialRenderSettingsHeading() {
  const title = document.getElementById("vpRenderSettingsTitle");
  const selectedCount = studioMatState.materials.filter(material => material.selected).length;
  const engineLabel = activeMaterialRenderEngine === "corona_max" ? "Corona CPU • 3ds Max" : "Cycles • local";
  if (title) {
    title.textContent = materialRenderSettingsMode === "batch"
      ? `Render hàng loạt • ${selectedCount} vật liệu • ${engineLabel}`
      : `Render vật liệu đang xem • ${engineLabel}`;
  }
}

async function refreshMaterialRenderEngines() {
  const status = document.getElementById("materialRenderEngineStatus");
  const select = document.getElementById("selMaterialRenderEngine");
  if (!status || !select) return;
  status.textContent = "Đang kiểm tra Blender và Corona trên máy này…";
  try {
    const response = await fetch("/api/material/render-engines", { cache: "no-store" });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    materialRenderEngineAvailability = data.engines || {};
    const corona = materialRenderEngineAvailability.corona_max || {};
    const option = select.querySelector('option[value="corona_max"]');
    if (option) option.disabled = corona.available !== true;
    if (select.value === "corona_max" && corona.available !== true) select.value = "cycles";
    onMaterialRenderEngineChanged();
  } catch (error) {
    materialRenderEngineAvailability = null;
    const option = select.querySelector('option[value="corona_max"]');
    if (option) option.disabled = true;
    status.textContent = `Chưa kiểm tra được Corona: ${error.message || error}`;
  }
}

function onMaterialRenderEngineChanged() {
  const select = document.getElementById("selMaterialRenderEngine");
  if (!select) return;
  activeMaterialRenderEngine = select.value === "corona_max" ? "corona_max" : "cycles";
  const corona = materialRenderEngineAvailability?.corona_max || {};
  const status = document.getElementById("materialRenderEngineStatus");
  if (status) {
    status.textContent = activeMaterialRenderEngine === "corona_max"
      ? "Corona chạy local qua 3ds Max Batch trên CPU. Tone mapping tắt; app sẽ báo rõ nếu thiếu plugin hoặc license."
      : "Cycles chạy local; các điều khiển màu ảnh bên dưới áp dụng cho Cycles.";
    if (activeMaterialRenderEngine === "corona_max" && corona.available === false) {
      status.textContent = corona.reason || "Chưa tìm thấy 3ds Max và Corona trên máy này.";
    }
  }
  const sampleLabel = document.getElementById("lblRenderSampleCount");
  const sampleSelect = document.getElementById("selCyclesSamples");
  if (sampleLabel) sampleLabel.firstChild.textContent = activeMaterialRenderEngine === "corona_max" ? "Pass limit" : "Mẫu";
  if (sampleSelect) {
    for (const option of sampleSelect.options) {
      const value = option.value;
      option.textContent = activeMaterialRenderEngine === "corona_max" ? `${value} pass` : `${value} spp`;
    }
    sampleSelect.setAttribute("aria-label", activeMaterialRenderEngine === "corona_max" ? "Giới hạn pass Corona" : "Số mẫu Cycles");
  }
  const outputDepth = document.getElementById("lblCyclesOutputDepth");
  if (outputDepth) outputDepth.hidden = activeMaterialRenderEngine === "corona_max";
  for (const id of ["renderExposure", "renderViewTransform", "renderLook"]) {
    const control = document.getElementById(id);
    if (control) control.disabled = activeMaterialRenderEngine === "corona_max";
  }
  updateMaterialRenderSettingsHeading();
}

function closeMaterialRenderSettings() {
  const row = document.getElementById("vpRenderSettingsRow");
  if (row) row.hidden = true;
  materialRenderSettingsMode = "single";
}

function updateMaterialRenderAspectControls() {
  const aspect = document.getElementById("selCyclesAspect")?.value || "1:1";
  const custom = document.getElementById("vpRenderCustomSize");
  if (custom) custom.hidden = aspect !== "custom";
}

function readMaterialRenderSettings() {
  const aspect = document.getElementById("selCyclesAspect")?.value || "1:1";
  const longEdge = Number(document.getElementById("selCyclesResolution")?.value || 2048);
  let width;
  let height;
  if (aspect === "custom") {
    width = Number(document.getElementById("inpCyclesWidth")?.value || 2048);
    height = Number(document.getElementById("inpCyclesHeight")?.value || 2048);
  } else {
    const [numerator, denominator] = aspect.split(":").map(Number);
    const ratio = numerator / denominator;
    if (!Number.isFinite(ratio) || ratio <= 0) throw new Error("Tỉ lệ ảnh không hợp lệ.");
    if (ratio >= 1) {
      width = longEdge;
      height = Math.max(256, Math.round(longEdge / ratio));
    } else {
      height = longEdge;
      width = Math.max(256, Math.round(longEdge * ratio));
    }
  }
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 256 || height < 256 || width > 4096 || height > 4096) {
    throw new Error("Chiều rộng và chiều cao phải nằm trong khoảng 256–4096 px.");
  }
  if (width * height > 16777216) throw new Error("Ảnh vượt giới hạn 16,7 triệu pixel cho mỗi vật liệu.");
  return {
    width,
    height,
    samples: Number(document.getElementById("selCyclesSamples")?.value || 512),
    denoise: Boolean(document.getElementById("chkCyclesDenoise")?.checked),
    output_depth: Number(document.getElementById("selCyclesOutputDepth")?.value || 16),
    render_settings: window.MaterialRenderSettings?.get()
  };
}

function submitMaterialRenderFromSettings() {
  let settings;
  try {
    settings = readMaterialRenderSettings();
  } catch (error) {
    showToast(`⚠️ ${error.message || "Thông số render không hợp lệ."}`);
    return;
  }
  if (materialRenderSettingsMode === "batch") return renderMaterialBatchCycles(settings);
  return renderMaterialCycles(settings);
}

async function cancelMaterialRender() {
  if (!activeMaterialRenderJobId) return;
  const cancelButton = document.getElementById("btnCancelMaterialRender");
  if (cancelButton) cancelButton.disabled = true;
  try {
    const response = await fetch(`/api/material/render-jobs/${encodeURIComponent(activeMaterialRenderJobId)}/cancel`, {
      method: "POST"
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    const loaderText = document.getElementById("lblCanvasLoaderText");
    if (loaderText) loaderText.textContent = data.job?.message || "Đang gửi yêu cầu dừng render...";
  } catch (error) {
    showToast(`⚠️ Không gửi được yêu cầu hủy render: ${error.message || error}`);
  } finally {
    if (cancelButton) cancelButton.disabled = false;
  }
}

async function renderMaterialCycles(settings = null) {
  const material = studioMatState.materials[studioMatState.activeIdx];
  if (!material) {
    showToast("⚠️ Chọn vật liệu trong bảng trước khi render.");
    return;
  }
  if (!settings) {
    try { settings = readMaterialRenderSettings(); }
    catch (error) { showToast(`⚠️ ${error.message || "Thông số render không hợp lệ."}`); return; }
  }
  if (!updateActiveMaterialUVFromControls()) return;
  if (!updateActiveMaterialBumpDistance(document.getElementById("matBumpDistanceMm")?.value
    ?? (isWoodMaterialScenePreset(mat3dSceneState.scenePreset) ? 0.4 : 0.8))) return;
  return executeMaterialRender("single", settings, [JSON.parse(JSON.stringify(material))]);
}

async function renderMaterialBatchCycles(settings = null) {
  const selected = studioMatState.materials.filter(material => material.selected);
  if (!selected.length) {
    showToast("⚠️ Chọn ít nhất một vật liệu trong bảng để render hàng loạt.");
    return;
  }
  if (selected.length > 100) {
    showToast("⚠️ Một lượt render hỗ trợ tối đa 100 vật liệu.");
    return;
  }
  if (!settings) {
    try { settings = readMaterialRenderSettings(); }
    catch (error) { showToast(`⚠️ ${error.message || "Thông số render không hợp lệ."}`); return; }
  }
  return executeMaterialRender("batch", settings, selected.map(material => JSON.parse(JSON.stringify(material))));
}

function updateMaterialRenderProgress(job, isBatch, materialCount = 1) {
  const wrapper = document.getElementById("materialRenderProgress");
  const fill = document.getElementById("materialRenderProgressFill");
  const percentLabel = document.getElementById("materialRenderProgressPercent");
  const detailLabel = document.getElementById("materialRenderProgressText");
  if (!wrapper || !fill || !percentLabel || !detailLabel) return;

  const progress = job?.progress && typeof job.progress === "object" ? job.progress : {};
  const status = String(job?.status || "");
  const percent = status === "completed"
    ? 100
    : Math.max(0, Math.min(100, Math.round(Number(progress.percent) || 0)));
  fill.style.width = `${percent}%`;
  percentLabel.textContent = `${percent}%`;
  wrapper.setAttribute("aria-valuenow", String(percent));

  if (isBatch) {
    const total = Number(progress.total) || materialCount;
    const completed = Number(progress.current ?? progress.completed) || 0;
    const currentName = progress.current_material || "";
    const itemPercent = Number.isFinite(Number(progress.material_percent))
      ? ` • vật liệu ${Math.round(Number(progress.material_percent))}%`
      : "";
    detailLabel.textContent = `${Math.min(completed, total)}/${total} đã xong${currentName ? ` • đang render ${currentName}${itemPercent}` : ""}`;
  } else if (Number(progress.samples_total) > 0) {
    detailLabel.textContent = activeMaterialRenderEngine === "corona_max"
      ? `Pass ${Number(progress.samples) || 0}/${Number(progress.samples_total)} • Corona CPU`
      : `Sample ${Number(progress.samples) || 0}/${Number(progress.samples_total)} • Cycles`;
  } else {
    const waitingMessage = activeMaterialRenderEngine === "corona_max" ? "Đang chờ 3ds Max Batch/Corona trên CPU..." : "Đang chờ GPU render Cycles...";
    detailLabel.textContent = job?.message || (status === "queued" ? waitingMessage : "Đang chuẩn bị render...");
  }
}

async function executeMaterialRender(mode, settings, materials) {
  const isBatch = mode === "batch";
  const engine = document.getElementById("selMaterialRenderEngine")?.value === "corona_max" ? "corona_max" : "cycles";
  activeMaterialRenderEngine = engine;
  if (engine === "corona_max" && materialRenderEngineAvailability?.corona_max?.available !== true) {
    const reason = materialRenderEngineAvailability?.corona_max?.reason || "Chưa xác nhận được 3ds Max và Corona trên máy này.";
    showToast(`⚠️ ${reason}`);
    return;
  }
  if (engine === "corona_max" && (mat3dSceneState.activeModelType || "sphere") !== "sphere") {
    showToast("⚠️ Corona hiện hỗ trợ mẫu quả cầu. Chuyển mẫu sang Quả cầu rồi render lại.");
    return;
  }
  const engineLabel = engine === "corona_max" ? "Corona qua 3ds Max Batch (CPU)" : "Blender Cycles local";
  if (materialPersistenceClient) await materialPersistenceClient.flushAll();
  const material = materials[0];
  const renderMaterials = materials.map(source => {
    const copy = JSON.parse(JSON.stringify(source));
    if (!copy.bump?.path && studioMatState.sharedBump?.path) copy.bump = { ...studioMatState.sharedBump };
    if (!copy.surface && window.MaterialSurfaceState) {
      copy.surface = window.MaterialSurfaceState.serializeSurface(
        window.MaterialSurfaceState.resolveSurface(copy, studioMatState.sharedBump || null)
      );
    }
    return copy;
  });
  const renderButton = document.getElementById("btnSnapshot4K");
  const startButton = document.getElementById("btnStartMaterialRender");
  const batchButton = document.getElementById("btnStartBatchMaterialRender");
  const cancelButton = document.getElementById("btnCancelMaterialRender");
  const loader = document.getElementById("matCanvasLoading");
  const loaderText = document.getElementById("lblCanvasLoaderText");
  const { width, height, samples, denoise, output_depth } = settings;
  const wasPathTracing = mat3dSceneState.realtimeEngine.enabled;
  const cameraState = pathTracerCameraState(width / height);
  if (!cameraState) throw new Error("Không đọc được trạng thái camera của Studio.");
  let terminal = false;
  stopAutomaticMaterialPreview({ manualRender: true });
  releaseMaterialPreviewGpuResources();
  if (renderButton) renderButton.disabled = true;
  if (startButton) startButton.disabled = true;
  if (batchButton) batchButton.disabled = true;
  if (loaderText) loaderText.textContent = isBatch
    ? `Đang xếp hàng ${materials.length} vật liệu • ${width}×${height} • ${engine === "corona_max" ? `${samples} pass` : `${samples} spp`}...`
    : `Đang tạo job ${engineLabel} ${width}×${height}...`;
  if (loader) {
    loader.classList.add("is-rendering");
    loader.style.display = "flex";
  }
  updateMaterialRenderProgress({ status: "queued", message: "Đang chờ GPU...", progress: { percent: 0 } }, isBatch, materials.length);
  if (cancelButton) {
    cancelButton.style.display = "inline-flex";
    cancelButton.disabled = false;
  }
  showToast(isBatch
    ? `✨ Đang render tuần tự ${materials.length} vật liệu bằng ${engineLabel}.`
    : `✨ Đang render bằng ${engineLabel}.`);
  try {
    const idempotencyKey = window.crypto?.randomUUID
      ? window.crypto.randomUUID()
      : `material-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const response = await fetch(isBatch ? "/api/material/render-batches" : "/api/material/render-jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({
        ...(isBatch ? { materials: renderMaterials } : { material: renderMaterials[0] }),
        engine,
        ...(engine === "corona_max" ? { reference_scene_id: "studio-generated-v1" } : {}),
        preview_model: mat3dSceneState.activeModelType || "sphere",
        scene_preset: mat3dSceneState.scenePreset || "wood_product_v1",
        width,
        height,
        samples,
        denoise,
        output_depth,
        camera_state: cameraState,
        light_angle: settings.render_settings?.lighting?.angle_degrees ?? mat3dSceneState.realtimeEngine.lightAngle,
        render_settings: settings.render_settings,
        environment_preset: mat3dSceneState.realtimeEngine.currentEnvPreset
      })
    });
    let job = await response.json().catch(() => ({}));
    if (!response.ok || !job.id) {
      throw new Error(job.detail || `Không tạo được render job (HTTP ${response.status}).`);
    }
    activeMaterialRenderJobId = job.id;

    while (!["completed", "failed", "cancelled"].includes(job.status)) {
      updateMaterialRenderProgress(job, isBatch, materials.length);
      if (loaderText) {
        const progress = job.progress;
        const count = isBatch && progress?.total
          ? ` • ${progress.completed || 0}/${progress.total} hoàn tất${progress.failed ? `, ${progress.failed} lỗi` : ""}`
          : "";
      loaderText.textContent = `${job.message || `${engineLabel}: ${job.stage || job.status}...`}${count}`;
      }
      await new Promise(resolve => setTimeout(resolve, 900));
      const statusResponse = await fetch(`/api/material/render-jobs/${encodeURIComponent(job.id)}`, { cache: "no-store" });
      const statusData = await statusResponse.json().catch(() => ({}));
      if (!statusResponse.ok) throw new Error(statusData.detail || `Không đọc được trạng thái render (HTTP ${statusResponse.status}).`);
      job = statusData;
    }
    terminal = true;
    updateMaterialRenderProgress(job, isBatch, materials.length);
    if (job.status === "cancelled") {
      if (isBatch && job.progress?.items?.length) {
        renderMaterialBatchResults({
          items: job.progress.items,
          output_dir_relative: job.progress.output_dir_relative,
          completed_count: job.progress.completed || 0,
          failed_count: job.progress.failed || 0,
          total_count: job.progress.total || materials.length,
          cancelled: true
        });
      }
      throw new Error(isBatch ? "Đã hủy render hàng loạt. Ảnh đã hoàn tất vẫn được giữ lại." : "Đã hủy render.");
    }
    if (job.status === "failed") throw new Error(job.error || job.message || "Render thất bại.");
    const data = job.result;
    if (!data || !data.success) throw new Error("Render job hoàn tất nhưng thiếu ảnh kết quả.");

    if (isBatch) {
      renderMaterialBatchResults(data);
      showToast(`✅ Batch hoàn tất: ${data.completed_count}/${data.total_count} ảnh • ${data.width}×${data.height} • ${data.samples} spp${data.failed_count ? ` • ${data.failed_count} lỗi` : ""}`);
    } else {
      const link = document.createElement("a");
      link.href = `/api/material/render-jobs/${encodeURIComponent(job.id)}/result`;
      let safeName = String(material.custom_name || material.name || material.id || "Material")
        .replace(/[\\/:*?"<>|\x00-\x1f\x7f]/g, "_")
        .trim()
        .replace(/^[. ]+|[. ]+$/g, "")
        .slice(0, 100)
        .replace(/[. ]+$/g, "") || "Material";
      if (/^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i.test(safeName)) safeName = `_${safeName}`;
      link.download = `${safeName}.png`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      const device = data.engine_label || data.device_name || data.device || (engine === "corona_max" ? "Corona" : "Cycles");
      const warning = Array.isArray(data.warnings) && data.warnings.length ? ` • ${data.warnings.join(" ")}` : "";
      showToast(`✅ ${device} hoàn tất ${data.width}×${data.height} • ${engine === "corona_max" ? `${data.samples} pass` : `${data.samples} spp`}${warning}`);
    }
  } catch (error) {
    if (activeMaterialRenderJobId && !terminal) {
      fetch(`/api/material/render-jobs/${encodeURIComponent(activeMaterialRenderJobId)}/cancel`, { method: "POST" }).catch(() => {});
    }
    showToast(`❌ ${error.message || "Không thể render ảnh."}`);
  } finally {
    restoreMaterialPreviewGpuResources();
    activeMaterialRenderJobId = null;
    if (renderButton) renderButton.disabled = false;
    if (startButton) startButton.disabled = false;
    if (batchButton) batchButton.disabled = false;
    if (loader) {
      loader.style.display = "none";
      loader.classList.remove("is-rendering");
    }
    if (loaderText) loaderText.textContent = "Đang tải phòng 3D & vật liệu...";
    if (cancelButton) {
      cancelButton.style.display = "none";
      cancelButton.disabled = false;
    }
    if (wasPathTracing && !mat3dSceneState.realtimeEngine.enabled) toggleRealtimeRender(true);
    materialCyclesPreviewState.manualRenderActive = false;
    if (materialCyclesPreviewState.previewRequested) queueAccurateMaterialPreview(900);
  }
}

function renderMaterialBatchResults(data) {
  const container = document.getElementById("materialRenderResultSummary");
  if (!container) return;
  container.replaceChildren();
  const heading = document.createElement("strong");
  const completed = Number(data.completed_count || 0);
  const total = Number(data.total_count || data.items?.length || 0);
  const failed = Number(data.failed_count || 0);
  heading.textContent = data.cancelled
    ? `Đã hủy sau ${completed}/${total} ảnh; các ảnh đã render vẫn được lưu.`
    : `Batch hoàn tất: ${completed}/${total} ảnh${failed ? ` • ${failed} ảnh lỗi` : ""}.`;
  container.appendChild(heading);
  if (data.output_dir_relative) {
    const openFolder = document.createElement("button");
    openFolder.type = "button";
    openFolder.className = "btn-micro green";
    openFolder.textContent = "📂 Mở thư mục render";
    openFolder.addEventListener("click", () => openOutputsFolder(data.output_dir_relative));
    container.appendChild(openFolder);
  }
  const list = document.createElement("div");
  list.className = "vp-render-result-list";
  for (const item of Array.isArray(data.items) ? data.items : []) {
    const row = document.createElement("div");
    row.className = "vp-render-result-item";
    const name = document.createElement("span");
    name.textContent = item.name || item.id || "Vật liệu";
    name.title = item.message || name.textContent;
    row.appendChild(name);
    if (item.status === "completed" && typeof item.image_url === "string" && item.image_url.startsWith("/files/outputs/material_renders/")) {
      const link = document.createElement("a");
      link.href = item.image_url;
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = "Mở ảnh";
      row.appendChild(link);
    } else {
      const status = document.createElement("span");
      status.textContent = item.status === "failed" ? `Lỗi: ${item.message || "render thất bại"}` : item.message || item.status;
      status.style.color = item.status === "failed" ? "#fca5a5" : "#94a3b8";
      row.appendChild(status);
    }
    list.appendChild(row);
  }
  container.appendChild(list);
  container.style.display = "block";
}

// Tên cũ được giữ để các nút ngoài viewport không còn xuất raster với nhãn 4K.
function take4KSnapshot() {
  return renderMaterialCycles();
}

// 2c. Khởi tạo 3D Studio preview bằng Three.js raster.
async function initMat3DScene() {
  if (mat3dSceneState.initialized) {
    onMatWindowResize();
    return;
  }
  if (mat3dSceneState.initializing) return;

  const container = document.getElementById("mat3dCanvasContainer");
  if (!container) return;

  if (typeof THREE === "undefined") {
    console.warn("Three.js chưa được tải!");
    return;
  }

  mat3dSceneState.initializing = true;
  try {
    await loadMaterialScenePresetManifest();
  } catch (error) {
    mat3dSceneState.initializing = false;
    console.error("Không tải được cấu hình khung cảnh vật liệu:", error);
    showToast("⚠️ Không tải được khung cảnh 3D. Hãy tải lại ứng dụng.");
    return;
  }
  if (!materialScenePresetManifest.presets[mat3dSceneState.scenePreset]) {
    mat3dSceneState.scenePreset = materialScenePresetManifest.default_preset || "wood_product_v1";
  }
  window.MaterialRenderSettings?.configure(materialScenePresetManifest, mat3dSceneState.scenePreset);
  mat3dSceneState.sceneSpec = getMaterialScenePresetSpec(mat3dSceneState.scenePreset);

  const width = container.clientWidth || 800;
  const height = container.clientHeight || 580;

  // Scene
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x131a28);
  mat3dSceneState.scene = scene;

  // Camera - Góc chính diện Studio tầm mắt trực diện Shader Ball như ảnh của user
  const initialCamera = mat3dSceneState.sceneSpec.camera;
  const camera = new THREE.PerspectiveCamera(Number(initialCamera.fov || 32), width / height, 0.1, 100);
  camera.position.fromArray(initialCamera.position || [0, 1.25, 2.15]);
  mat3dSceneState.camera = camera;

  // Renderer
  const renderer = new THREE.WebGLRenderer({
    antialias: true,
    powerPreference: "high-performance",
    preserveDrawingBuffer: false
  });
  renderer.setSize(width, height);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  container.appendChild(renderer.domElement);
  mat3dSceneState.renderer = renderer;
  const pathTracerCanvas = document.createElement("canvas");
  pathTracerCanvas.id = "matPathTracerCanvas";
  pathTracerCanvas.className = "mat-pathtracer-canvas";
  pathTracerCanvas.setAttribute("aria-label", "GPU path tracing material preview");
  pathTracerCanvas.style.display = "none";
  container.appendChild(pathTracerCanvas);
  mat3dSceneState.pathTracerCanvas = pathTracerCanvas;
  const cyclesPreviewImage = document.createElement("img");
  cyclesPreviewImage.id = "matCyclesPreviewImage";
  cyclesPreviewImage.className = "mat-cycles-preview-image";
  cyclesPreviewImage.alt = "Cycles preview chất lượng cao của vật liệu";
  cyclesPreviewImage.hidden = true;
  container.appendChild(cyclesPreviewImage);
  mat3dSceneState.cyclesPreviewImage = cyclesPreviewImage;
  materialCyclesPreviewState.image = cyclesPreviewImage;
  const cyclesPreviewStatus = document.createElement("div");
  cyclesPreviewStatus.id = "matCyclesPreviewStatus";
  cyclesPreviewStatus.className = "mat-cycles-preview-status";
  cyclesPreviewStatus.setAttribute("role", "status");
  cyclesPreviewStatus.setAttribute("aria-live", "polite");
  cyclesPreviewStatus.hidden = true;
  container.appendChild(cyclesPreviewStatus);
  mat3dSceneState.cyclesPreviewStatus = cyclesPreviewStatus;
  materialCyclesPreviewState.status = cyclesPreviewStatus;

  // Khởi tạo Studio HDR Environment Map chất lượng cao
  createStudioEnvironmentMap(renderer, mat3dSceneState.realtimeEngine.currentEnvPreset);

  // OrbitControls
  const controls = new THREE.OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.05;
  controls.target.fromArray(initialCamera.target || [0, 1.22, 0]);
  const restoredCamera = restoreMaterialSceneCamera(camera, controls, mat3dSceneState.scenePreset);
  if (!restoredCamera) mat3dSceneState.cameraCustomized = false;
  if (!mat3dSceneState.cameraCustomized) {
    applyMaterialSceneCameraFit(mat3dSceneState.sceneSpec, width / Math.max(1, height), camera, controls);
    saveMaterialSceneCamera();
  }
  controls.maxDistance = 5.5;
  controls.minDistance = 0.8;
  controls.maxPolarAngle = Math.PI / 2 - 0.02; // Không nhìn dưới mặt sàn
  mat3dSceneState.controls = controls;

  // ================= DỰNG CĂN PHÒNG 2 TƯỜNG + 1 CỬA SỔ + 1 BÀN XÁM + QUẢ CẦU =================
  // 1. Mặt Sàn Phòng (Floor)
  const floorGeo = new THREE.PlaneGeometry(14, 14);
  const floorMat = new THREE.MeshStandardMaterial({
    color: 0xd6d2c8,
    roughness: 0.68,
    metalness: 0.02
  });
  const floorMesh = new THREE.Mesh(floorGeo, floorMat);
  floorMesh.rotation.x = -Math.PI / 2;
  floorMesh.position.set(0, 0, 0);
  floorMesh.receiveShadow = true;
  scene.add(floorMesh);
  mat3dSceneState.floorMesh = floorMesh;

  // 2. Tường Sau (Back Wall - 1 trong 2 tường phòng)
  const wallMat = new THREE.MeshStandardMaterial({
    color: 0xedeae3,
    roughness: 0.88,
    metalness: 0.0
  });
  const wallGeo = new THREE.PlaneGeometry(14, 6.5);
  const wallMesh = new THREE.Mesh(wallGeo, wallMat);
  wallMesh.position.set(0, 3.25, -3.5);
  wallMesh.receiveShadow = true;
  scene.add(wallMesh);
  mat3dSceneState.wallMesh = wallMesh;

  // Len chân tường sau (Baseboard)
  const baseboardMat = new THREE.MeshStandardMaterial({ color: 0xc4beb3, roughness: 0.7 });
  const baseboardBack = new THREE.Mesh(new THREE.BoxGeometry(14, 0.1, 0.03), baseboardMat);
  baseboardBack.position.set(0, 0.05, -3.48);
  baseboardBack.receiveShadow = true;
  scene.add(baseboardBack);

  // 3. Tường Bên Trái (Left Wall có trổ Cửa Sổ Kiến Trúc)
  const leftWallGroup = new THREE.Group();
  leftWallGroup.name = "left_wall_group";

  // Mảng tường dưới bậu cửa sổ
  const wallBot = new THREE.Mesh(new THREE.BoxGeometry(0.12, 1.15, 2.4), wallMat);
  wallBot.position.set(-3.8, 0.575, 0);
  wallBot.receiveShadow = true;
  wallBot.castShadow = true;
  leftWallGroup.add(wallBot);

  // Mảng tường trên cửa sổ
  const wallTop = new THREE.Mesh(new THREE.BoxGeometry(0.12, 2.85, 2.4), wallMat);
  wallTop.position.set(-3.8, 5.075, 0);
  wallTop.receiveShadow = true;
  wallTop.castShadow = true;
  leftWallGroup.add(wallTop);

  // Mảng tường góc trong (nối với tường sau)
  const wallBackSide = new THREE.Mesh(new THREE.BoxGeometry(0.12, 6.5, 2.3), wallMat);
  wallBackSide.position.set(-3.8, 3.25, -2.35);
  wallBackSide.receiveShadow = true;
  wallBackSide.castShadow = true;
  leftWallGroup.add(wallBackSide);

  // Mảng tường phía trước
  const wallFrontSide = new THREE.Mesh(new THREE.BoxGeometry(0.12, 6.5, 3.2), wallMat);
  wallFrontSide.position.set(-3.8, 3.25, 2.8);
  wallFrontSide.receiveShadow = true;
  wallFrontSide.castShadow = true;
  leftWallGroup.add(wallFrontSide);

  // Len chân tường trái
  const baseboardLeft1 = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.1, 2.3), baseboardMat);
  baseboardLeft1.position.set(-3.73, 0.05, -2.35);
  baseboardLeft1.receiveShadow = true;
  leftWallGroup.add(baseboardLeft1);

  const baseboardLeft2 = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.1, 2.4), baseboardMat);
  baseboardLeft2.position.set(-3.73, 0.05, 0);
  baseboardLeft2.receiveShadow = true;
  leftWallGroup.add(baseboardLeft2);

  const baseboardLeft3 = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.1, 3.2), baseboardMat);
  baseboardLeft3.position.set(-3.73, 0.05, 2.8);
  baseboardLeft3.receiveShadow = true;
  leftWallGroup.add(baseboardLeft3);

  scene.add(leftWallGroup);
  mat3dSceneState.leftWallGroup = leftWallGroup;

  // 4. Khung Cửa Sổ Kiến Trúc & Mặt Kính (Window Frame & Glass)
  const windowGroup = new THREE.Group();
  windowGroup.name = "window_group";

  const frameMat = new THREE.MeshStandardMaterial({
    color: 0x1e242d,
    roughness: 0.35,
    metalness: 0.2
  });

  // Bậu cửa sổ nhô nhẹ vào trong phòng
  const sillMesh = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.045, 2.5), frameMat);
  sillMesh.position.set(-3.72, 1.15, 0);
  sillMesh.receiveShadow = true;
  sillMesh.castShadow = true;
  windowGroup.add(sillMesh);

  // Khung viền ngoài cửa sổ
  const frameThick = 0.06;
  const frameDepth = 0.14;
  const fTop = new THREE.Mesh(new THREE.BoxGeometry(frameDepth, frameThick, 2.4), frameMat);
  fTop.position.set(-3.8, 3.65 - frameThick / 2, 0);
  fTop.castShadow = true;
  windowGroup.add(fTop);

  const fBot = new THREE.Mesh(new THREE.BoxGeometry(frameDepth, frameThick, 2.4), frameMat);
  fBot.position.set(-3.8, 1.15 + frameThick / 2, 0);
  fBot.castShadow = true;
  windowGroup.add(fBot);

  const fSide1 = new THREE.Mesh(new THREE.BoxGeometry(frameDepth, 2.5, frameThick), frameMat);
  fSide1.position.set(-3.8, 2.4, -1.2 + frameThick / 2);
  fSide1.castShadow = true;
  windowGroup.add(fSide1);

  const fSide2 = new THREE.Mesh(new THREE.BoxGeometry(frameDepth, 2.5, frameThick), frameMat);
  fSide2.position.set(-3.8, 2.4, 1.2 - frameThick / 2);
  fSide2.castShadow = true;
  windowGroup.add(fSide2);

  // Đố đứng giữa cửa sổ (Mullion)
  const fMullion = new THREE.Mesh(new THREE.BoxGeometry(frameDepth * 0.85, 2.5, 0.045), frameMat);
  fMullion.position.set(-3.8, 2.4, 0);
  fMullion.castShadow = true;
  windowGroup.add(fMullion);

  // Đố ngang chia ô cửa sổ (Transoms)
  const fTransom1 = new THREE.Mesh(new THREE.BoxGeometry(frameDepth * 0.85, 0.045, 2.4), frameMat);
  fTransom1.position.set(-3.8, 1.95, 0);
  fTransom1.castShadow = true;
  windowGroup.add(fTransom1);

  const fTransom2 = new THREE.Mesh(new THREE.BoxGeometry(frameDepth * 0.85, 0.045, 2.4), frameMat);
  fTransom2.position.set(-3.8, 2.85, 0);
  fTransom2.castShadow = true;
  windowGroup.add(fTransom2);

  // Kính cửa sổ (Glass pane)
  const glassMat = new THREE.MeshPhysicalMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0.28,
    transmission: 0.88,
    roughness: 0.05,
    ior: 1.52,
    reflectivity: 0.5
  });
  const glassMesh = new THREE.Mesh(new THREE.BoxGeometry(0.015, 2.4, 2.3), glassMat);
  glassMesh.position.set(-3.8, 2.4, 0);
  windowGroup.add(glassMesh);

  // Hậu cảnh bầu trời sáng dịu phía ngoài cửa sổ
  const skyMesh = new THREE.Mesh(
    new THREE.PlaneGeometry(16, 12),
    new THREE.MeshBasicMaterial({ color: 0xcde1f5, side: THREE.DoubleSide })
  );
  skyMesh.rotation.y = Math.PI / 2;
  skyMesh.position.set(-6.5, 3.5, 0);
  windowGroup.add(skyMesh);

  scene.add(windowGroup);
  mat3dSceneState.windowGroup = windowGroup;

  // 5. Chiếc Bàn Xám Trung Tính (Neutral Gray Studio Table)
  mat3dSceneState.tableGroup = createStudioTableModel();
  scene.add(mat3dSceneState.tableGroup);

  // 5b. Mặt phẳng Contact Shadow (Ambient Occlusion tiếp xúc chân thực trên mặt bàn)
  const contactGeo = new THREE.PlaneGeometry(1.6, 1.6);
  const contactMat = new THREE.MeshBasicMaterial({
    map: createContactShadowTexture(),
    transparent: true,
    opacity: 0.15, // Mặc định ở Preview Thường: mờ nhạt
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -2.0,
    polygonOffsetUnits: -4.0
  });
  const contactMesh = new THREE.Mesh(contactGeo, contactMat);
  contactMesh.rotation.x = -Math.PI / 2;
  contactMesh.position.set(0, 0.8505, 0); // Ngay trên mặt bàn Y = 0.85
  scene.add(contactMesh);
  mat3dSceneState.contactShadowMesh = contactMesh;

  // Vách tường hậu cảnh Studio kiến trúc (ngay sau bàn tạo nền phẳng mịn như ảnh của user)
  const studioWallGeo = new THREE.PlaneGeometry(8, 6);
  const studioWallMat = new THREE.MeshStandardMaterial({
    color: 0xc4c9d4,
    roughness: 0.88,
    metalness: 0.0
  });
  const studioWall = new THREE.Mesh(studioWallGeo, studioWallMat);
  studioWall.position.set(0, 2.2, -0.85);
  studioWall.receiveShadow = true;
  scene.add(studioWall);
  mat3dSceneState.studioWall = studioWall;
  mat3dSceneState.sceneBackdropObjects = [
    floorMesh, wallMesh, leftWallGroup, windowGroup, mat3dSceneState.tableGroup, contactMesh, studioWall
  ];
  createWoodCornerScene(scene, mat3dSceneState.sceneSpec);

  // 6. Vật Liệu Quả Cầu Chính (MeshPhysicalMaterial chuẩn Corona/V-Ray PBR Archviz)
  const initialIor = 1.52;
  const sphereMaterial = new THREE.MeshPhysicalMaterial({
    color: 0xffffff,
    roughness: 0.28,
    metalness: 0.0,
    ior: initialIor,
    reflectivity: 0.55,
    clearcoat: 0.0,
    clearcoatRoughness: 0.18,
    envMapIntensity: 1.35
  });
  mat3dSceneState.sphereMaterial = sphereMaterial;

  // 7. Dựng Shader Ball & Quả Cầu Vật Liệu trên mặt bàn
  mat3dSceneState.models.shader_ball = createShaderBallModel(sphereMaterial, frameMat);
  mat3dSceneState.models.sphere = createSphereModel(sphereMaterial);
  mat3dSceneState.models.product_ring = createProductRingModel(sphereMaterial);
  scene.add(mat3dSceneState.models.shader_ball);
  scene.add(mat3dSceneState.models.sphere);
  scene.add(mat3dSceneState.models.product_ring);

  // Mặc định hiển thị Shader Ball Pro chuẩn Archviz như ảnh của user
  switchTestModel(mat3dSceneState.sceneSpec.model || "sphere");

  // ================= HỆ THỐNG ÁNH SÁNG STUDIO ARCHVIZ (KEY / FILL / AMBIENT) =================
  const lightsGroup = new THREE.Group();
  lightsGroup.name = "studio_lights_rig";
  lightsGroup.position.set(0, 0, 0); // Đặt tại gốc tọa độ để target chuẩn xác

  // 1. Key Light Studio (Nắng chính từ Góc Trước - Phải trên tạo vệt Specular rực rỡ)
  const keyLight = new THREE.DirectionalLight(0xfff8ee, 1.85);
  keyLight.position.fromArray(mat3dSceneState.sceneSpec.lights?.key_position || [2.8, 3.8, 2.8]);
  keyLight.castShadow = true;
  keyLight.shadow.mapSize.width = 2048;
  keyLight.shadow.mapSize.height = 2048;
  keyLight.shadow.camera.near = 0.5;
  keyLight.shadow.camera.far = 15;
  keyLight.shadow.camera.left = -2.5;
  keyLight.shadow.camera.right = 2.5;
  keyLight.shadow.camera.top = 2.5;
  keyLight.shadow.camera.bottom = -2.5;
  keyLight.shadow.bias = -0.00005;
  keyLight.shadow.normalBias = 0.035;

  keyLight.target.position.fromArray(mat3dSceneState.sceneSpec.lights?.key_target || [0, 1.22, 0]);
  lightsGroup.add(keyLight.target);
  lightsGroup.add(keyLight);
  mat3dSceneState.keyLight = keyLight;
  mat3dSceneState.keyLightBasePos = keyLight.position.clone();

  // 2. Fill Light (Ánh sáng phụ dịu nhẹ từ Trước - Trái)
  const fillPower = Math.max(0, Number(mat3dSceneState.sceneSpec.lights?.fill_power ?? 450));
  const fillLight = new THREE.DirectionalLight(0xdce7f5, 0.65 * fillPower / 450);
  fillLight.position.fromArray(mat3dSceneState.sceneSpec.lights?.fill_position || [-2.8, 2.7, 2.2]);
  fillLight.target.position.fromArray(mat3dSceneState.sceneSpec.lights?.fill_target || [0, 1.22, 0]);
  lightsGroup.add(fillLight.target);
  lightsGroup.add(fillLight);
  mat3dSceneState.fillLight = fillLight;

  // 3. Ambient Light (Môi trường khuếch tán)
  const ambientLight = new THREE.AmbientLight(0xfff6ed, 0.38);
  lightsGroup.add(ambientLight);
  mat3dSceneState.ambientLight = ambientLight;

  // Hướng sáng mặt trước ổn định
  lightsGroup.rotation.y = 0.0;
  mat3dSceneState.realtimeEngine.lightAngle = MATERIAL_STUDIO_LIGHT_REFERENCE_ANGLE;

  scene.add(lightsGroup);
  mat3dSceneState.lightsGroup = lightsGroup;

  mat3dSceneState.initialized = true;
  mat3dSceneState.initializing = false;
  const sceneSelect = document.getElementById("selMatScenePreset");
  if (sceneSelect) sceneSelect.value = mat3dSceneState.scenePreset;
  const qualitySelect = document.getElementById("selMaterialPreviewQuality");
  if (qualitySelect) qualitySelect.value = mat3dSceneState.previewQuality;
  setMatScenePreset(mat3dSceneState.scenePreset, { persist: false, resetCamera: false });
  const lightSlider = document.getElementById("vpSliderLight");
  handleStudioLightSlider(lightSlider ? lightSlider.value : MATERIAL_STUDIO_LIGHT_REFERENCE_ANGLE);
  window.MaterialRenderSettings?.bind(settings => {
    const angle = settings?.lighting?.angle_degrees;
    if (Number.isFinite(Number(angle))) {
      const control = document.getElementById("vpSliderLight");
      if (control) control.value = String(angle);
      if (Number(mat3dSceneState.realtimeEngine.lightAngle) !== Number(angle)) handleStudioLightSlider(angle);
    }
    queueAccurateMaterialPreview(350);
  });

  // Nạp texture mặc định
  mat3dSceneState.currentFile = null;
  mat3dSceneState.currentFilePath = "sample/MELAMINE S6/21334-bitmap-van-go-mdf-phu-melamine-s6-crop.jpg";
  loadMatTextureFromUrl("/sample/MELAMINE%20S6/21334-bitmap-van-go-mdf-phu-melamine-s6-crop.jpg", "21334-bitmap-van-go-mdf-phu-melamine-s6-crop.jpg");

  // Khởi tạo Canvas Noise và cài đặt mặc định ở chế độ Preview Thường
  initRtNoiseCanvas();
  applyRealtimeEngineSettings(false);

  // WebGL giữ tương tác mượt; sau khi dừng chỉnh, preview tự tinh chỉnh bằng Cycles.
  let isOrbitDragging = false;
  controls.addEventListener("start", () => {
    isOrbitDragging = true;
    mat3dSceneState.cameraCustomized = true;
    interruptCyclesPreviewForCamera();
    const rt = mat3dSceneState.realtimeEngine;
    if (rt) {
      rt.isInteracting = true;
      if (rt.enabled) {
        updateRealtimeHUD(
          rt.accuratePreviewActive ? "WebGL preview • camera đang di chuyển" : "GPU path tracing • camera đang di chuyển",
          false
        );
      }
    }
  });
  controls.addEventListener("end", () => {
    isOrbitDragging = false;
    saveMaterialSceneCamera();
  });
  window.addEventListener("pointerup", () => { isOrbitDragging = false; });
  window.addEventListener("mouseup", () => { isOrbitDragging = false; });

  let lastCamPos = camera.position.clone();
  let lastCamRot = camera.rotation.clone();

  function animate() {
    requestAnimationFrame(animate);

    const rt = mat3dSceneState.realtimeEngine;
    if (rt?.suspendForFinalRender) return;

    // Turntable 360° Xoay Tự Động
    if (rt && rt.turntable && mat3dSceneState.activeModelGroup) {
      mat3dSceneState.activeModelGroup.rotation.y += 0.008;
    }

    // Cập nhật điều khiển OrbitControls trước để damping được tính toán đầy đủ
    controls.update();

    // Nhận diện chuyển động camera / xoay chuột Orbit chuẩn xác (Giải pháp 5)
    const camDistSq = camera.position.distanceToSquared(lastCamPos);
    const camRotDelta = Math.abs(camera.rotation.x - lastCamRot.x) + Math.abs(camera.rotation.y - lastCamRot.y);
    const isCameraMoving = isOrbitDragging || (camDistSq > 0.00005) || (camRotDelta > 0.0005);

    if (isCameraMoving) {
      lastCamPos.copy(camera.position);
      lastCamRot.copy(camera.rotation);
      if (rt) {
        if (!materialCyclesPreviewState.cameraInteracting) interruptCyclesPreviewForCamera();
        rt.isInteracting = true;
        if (rt.enabled) {
          updateRealtimeHUD(
            rt.accuratePreviewActive ? "WebGL preview • camera đang di chuyển" : "GPU path tracing • camera đang di chuyển",
            false
          );
        }
      }
    } else if (rt && rt.enabled) {
      const settledAfterInteraction = materialCyclesPreviewState.cameraInteracting;
      materialCyclesPreviewState.cameraInteracting = false;
      lastCamPos.copy(camera.position);
      lastCamRot.copy(camera.rotation);
      rt.isInteracting = false;
      if (settledAfterInteraction) queueAccurateMaterialPreview();
    }

    if (rt?.enabled && rt.pathTracer && mat3dSceneState.pathTracerCanvas?.style.display !== "none") {
      rt.pathTracer.updateCamera(pathTracerCameraState());
      const samples = rt.pathTracer.renderSample();
      const now = performance.now();
      if (now - rt.pathTracerLastHudUpdate > 250) {
        if (mat3dSceneState.cyclesPreviewImage && !mat3dSceneState.cyclesPreviewImage.hidden) {
          updateRealtimeHUD("Cycles preview • ảnh đã khử nhiễu", true);
        } else {
          const targetSamples = Number(rt.pathTracer.targetSamples) || 1024;
          const isDone = samples >= targetSamples;
          const status = rt.pathTracer.isCompiling
            ? "GPU path tracing • đang biên dịch shader"
            : samples > 0
              ? `GPU path tracing • ${Math.floor(samples)}/${targetSamples} spp${isDone ? " • đã khử nhiễu" : " • đang tích lũy và khử nhiễu dần"}`
              : "GPU path tracing • đang dựng BVH";
          updateRealtimeHUD(status, isDone);
        }
        rt.pathTracerLastHudUpdate = now;
      }
    } else if (rt?.enabled && !rt.accuratePreviewActive) {
      updateRealtimeHUD("GPU path tracing • đang khởi tạo", false);
    }

    if (!rt?.enabled || !rt.pathTracer || mat3dSceneState.pathTracerCanvas?.style.display === "none") {
      const now = performance.now();
      const shouldThrottleForCycles = rt?.accuratePreviewActive && now - rt.lastAccuratePreviewFrameAt < 50;
      if (!shouldThrottleForCycles) {
        renderer.render(scene, camera);
        if (rt?.accuratePreviewActive) rt.lastAccuratePreviewFrameAt = now;
      }
    }
  }
  animate();

  window.addEventListener("resize", onMatWindowResize);
}

// 3. Xử lý co giãn màn hình Viewport 3D
function onMatWindowResize() {
  const container = document.getElementById("mat3dCanvasContainer");
  if (!container || !mat3dSceneState.renderer || !mat3dSceneState.camera) return;
  const width = container.clientWidth || (container.parentElement ? container.parentElement.clientWidth : 0) || 800;
  const height = container.clientHeight || 580;
  if (width === 0 || height === 0) return;
  mat3dSceneState.camera.aspect = width / height;
  mat3dSceneState.camera.updateProjectionMatrix();
  if (!mat3dSceneState.cameraCustomized) {
    applyMaterialSceneCameraFit(mat3dSceneState.sceneSpec, width / height);
  }
  mat3dSceneState.renderer.setSize(width, height);
  if (mat3dSceneState.pathTracerCanvas && mat3dSceneState.realtimeEngine.pathTracer) {
    mat3dSceneState.realtimeEngine.pathTracer.resize(width, height);
    mat3dSceneState.realtimeEngine.pathTracer.updateCamera(pathTracerCameraState(width / height));
  }
}

// 4a. Thuật toán tạo Normal Map thời gian thực Sobel 3x3 chuẩn Archviz Studio (1024px)
function generateNormalMapCanvas(image, strength = 0.35) {
  const canvas = document.createElement("canvas");
  const maxDim = 1024;
  const aspect = (image.naturalWidth || 1) / (image.naturalHeight || 1);
  let w = maxDim;
  let h = Math.round(maxDim / aspect);
  if (aspect < 1) {
    h = maxDim;
    w = Math.round(maxDim * aspect);
  }
  canvas.width = Math.max(w, 64);
  canvas.height = Math.max(h, 64);
  const ctx = canvas.getContext("2d");
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height);

  const srcData = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const dstData = ctx.createImageData(canvas.width, canvas.height);
  const src = srcData.data;
  const dst = dstData.data;
  const s = strength * 4.5;

  const lum = new Float32Array(w * h);
  for (let i = 0, j = 0; i < src.length; i += 4, j++) {
    lum[j] = (src[i] * 0.299 + src[i + 1] * 0.587 + src[i + 2] * 0.114) / 255;
  }

  for (let y = 0; y < h; y++) {
    const yPrev = Math.max(0, y - 1) * w;
    const yCurr = y * w;
    const yNext = Math.min(h - 1, y + 1) * w;

    for (let x = 0; x < w; x++) {
      const xPrev = Math.max(0, x - 1);
      const xNext = Math.min(w - 1, x + 1);

      // Sobel X: [[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]]
      const dx = ((lum[yPrev + xNext] + 2 * lum[yCurr + xNext] + lum[yNext + xNext]) -
                  (lum[yPrev + xPrev] + 2 * lum[yCurr + xPrev] + lum[yNext + xPrev])) * s;

      // Sobel Y: [[-1, -2, -1], [0, 0, 0], [1, 2, 1]]
      const dy = ((lum[yNext + xPrev] + 2 * lum[yNext + x] + lum[yNext + xNext]) -
                  (lum[yPrev + xPrev] + 2 * lum[yPrev + x] + lum[yPrev + xNext])) * s;

      const dz = 1.0;
      const len = Math.sqrt(dx * dx + dy * dy + dz * dz);
      const idx = (y * w + x) * 4;

      dst[idx] = Math.round(((dx / len) * 0.5 + 0.5) * 255);
      dst[idx + 1] = Math.round(((dy / len) * 0.5 + 0.5) * 255);
      dst[idx + 2] = Math.round(((dz / len) * 0.5 + 0.5) * 255);
      dst[idx + 3] = 255;
    }
  }

  ctx.putImageData(dstData, 0, 0);
  return canvas;
}

// 4b. Thuật toán tạo Roughness Map (Glossiness vi mô) tự động tách theo thớ vân gỗ (1024px)
function generateRoughnessMapCanvas(image, baseRoughness = 0.30) {
  const canvas = document.createElement("canvas");
  const maxDim = 1024;
  const aspect = (image.naturalWidth || 1) / (image.naturalHeight || 1);
  let w = maxDim;
  let h = Math.round(maxDim / aspect);
  if (aspect < 1) {
    h = maxDim;
    w = Math.round(maxDim * aspect);
  }
  canvas.width = Math.max(w, 64);
  canvas.height = Math.max(h, 64);
  const ctx = canvas.getContext("2d");
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height);

  const srcData = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const d = srcData.data;

  // Lỗ tôm gỗ chìm / thớ gỗ đậm nhám hơn (0.45 - 0.65)
  // Phần thịt gỗ phẳng / lớp sơn bóng mịn hơn (0.18 - 0.28)
  for (let i = 0; i < d.length; i += 4) {
    const lum = (d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114) / 255;
    const val = Math.min(255, Math.max(0, Math.round((baseRoughness + (1.0 - lum) * 0.35) * 255)));
    d[i] = val;
    d[i + 1] = val;
    d[i + 2] = val;
  }
  ctx.putImageData(srcData, 0, 0);
  return canvas;
}

// 5. Nạp Texture vào Scene từ URL hoặc Image Element
function loadMatTextureFromUrl(url, fileName, requestToken = null) {
  const loaderEl = document.getElementById("matCanvasLoading");
  if (loaderEl) loaderEl.style.display = "flex";

  const img = new Image();
  img.crossOrigin = "anonymous";
  img.onload = () => {
    if (requestToken !== null && requestToken !== mat3dSceneState.previewLoadToken) return;
    mat3dSceneState.currentImageElement = img;
    mat3dSceneState.currentImageUrl = url;
    mat3dSceneState.currentFileName = fileName || "Texture.jpg";

    const thumb = document.getElementById("matCurrentThumb");
    if (thumb) thumb.src = url;

    const fnEl = document.getElementById("matCurrentFileName");
    if (fnEl) fnEl.textContent = mat3dSceneState.currentFileName;

    const resEl = document.getElementById("matCurrentFileRes");
    if (resEl) resEl.textContent = `${img.naturalWidth} × ${img.naturalHeight} px`;

    // Cập nhật tên vật liệu
    const nameInput = document.getElementById("matNameInput");
    if (nameInput) {
      const stem = mat3dSceneState.currentFileName.replace(/\.[^/.]+$/, "");
      nameInput.value = `Wood_${stem}`;
      mat3dSceneState.params.name = nameInput.value;
    }

    // 1. Three.js Texture Base Color (Anisotropic Filtering 16x)
    const maxAniso = (mat3dSceneState.renderer && mat3dSceneState.renderer.capabilities) ? mat3dSceneState.renderer.capabilities.getMaxAnisotropy() : 16;
    const texture = new THREE.Texture(img);
    texture.wrapS = THREE.RepeatWrapping;
    texture.wrapT = THREE.RepeatWrapping;
    texture.encoding = THREE.sRGBEncoding;
    texture.anisotropy = Math.min(16, maxAniso);
    texture.generateMipmaps = true;
    texture.minFilter = THREE.LinearMipmapLinearFilter;
    texture.magFilter = THREE.LinearFilter;
    applyMaterialUvForRole(texture, studioMatState.materials[studioMatState.activeIdx], "base_color", "material");
    texture.needsUpdate = true;
    mat3dSceneState.currentTexture = texture;

    // Ảnh màu chỉ điều khiển Base Color. Roughness và Bump lấy từ thông số/map nguồn riêng.
    const mat = mat3dSceneState.sphereMaterial;
    if (mat) {
      mat.map = texture;
      mat.envMapIntensity = 1.35;
      mat.needsUpdate = true;
    }

    if (mat3dSceneState.studioTextureMaterial) {
      mat3dSceneState.studioTextureMaterial.map = texture;
      mat3dSceneState.studioTextureMaterial.needsUpdate = true;
    }

    // Gán vào studio meshes nếu bật
    applyStudioBackdropTexture(mat3dSceneState.studioTextureEnabled);

    // Đồng bộ vật liệu sang các mesh của Shader Ball Pro nếu đã tải
    if (mat3dSceneState.models.shader_ball) {
      mat3dSceneState.models.shader_ball.traverse(c => {
        if (c.isMesh && c.name !== "core" && c.name !== "base") {
          c.material = mat;
        }
      });
    }

    updateMatHUD();
    resetRealtimePass();
    if (loaderEl) loaderEl.style.display = "none";
  };
  img.onerror = () => {
    if (loaderEl) loaderEl.style.display = "none";
    console.warn("Không thể tải ảnh:", url);
  };
  img.src = url;
}

// 6. Áp dụng Texture lên toàn bộ vách & sàn Studio (như ảnh 1, 2, 3)
// 6. Tùy chỉnh hiển thị hậu cảnh (giữ an toàn)
function applyStudioBackdropTexture(enabled) {
  // Phòng kiến trúc luôn giữ màu trung tính sang trọng để làm nổi bật vật liệu
}

function toggleMatStudioTexture(checked) {}
function toggleStudioTexBtn() {}
function toggleMatCoveLight(checked) {}
function toggleCoveLightBtn() {}

// 7. Đổi góc nhìn Studio theo Presets (Chính diện Shader Ball chuẩn như ảnh)
function setMatCameraView(preset) {
  document.querySelectorAll(".vp-cam-btn, .vp-icon-btn.cam-view, .vp-cam-chip, .vp-chip-btn").forEach(b => b.classList.remove("active"));

  if (!mat3dSceneState.camera || !mat3dSceneState.controls) return;

  const cameraSpec = mat3dSceneState.sceneSpec?.camera || {};
  if (cameraSpec.locked === true) preset = "angle";
  mat3dSceneState.currentCameraPreset = preset;
  const basePosition = new THREE.Vector3(...(cameraSpec.position || [0, 1.25, 2.15]));
  const baseTarget = new THREE.Vector3(...(cameraSpec.target || [0, 1.22, 0]));
  if (preset === "angle" || preset === "front") {
    // Dùng bố cục khung cảnh đang chọn.
    const btn = document.getElementById("btnCamAngle");
    if (btn) btn.classList.add("active");
    mat3dSceneState.camera.position.copy(basePosition);
    mat3dSceneState.camera.fov = Number(cameraSpec.fov || 32);
    mat3dSceneState.controls.target.copy(baseTarget);
    mat3dSceneState.cameraCustomized = false;
    const container = document.getElementById("mat3dCanvasContainer");
    const aspect = container?.clientWidth && container?.clientHeight
      ? container.clientWidth / container.clientHeight
      : mat3dSceneState.camera.aspect;
    applyMaterialSceneCameraFit(mat3dSceneState.sceneSpec, aspect);
  } else if (preset === "close") {
    // Cận cảnh vật liệu theo cùng hướng nhìn của cảnh hiện tại.
    const btn = document.getElementById("btnCamClose");
    if (btn) btn.classList.add("active");
    const direction = basePosition.clone().sub(baseTarget).normalize();
    mat3dSceneState.camera.position.copy(baseTarget).add(direction.multiplyScalar(3.4));
    mat3dSceneState.camera.fov = Number(cameraSpec.fov || 32);
    mat3dSceneState.controls.target.copy(baseTarget);
    mat3dSceneState.cameraCustomized = true;
  }
  mat3dSceneState.camera.updateProjectionMatrix();
  mat3dSceneState.controls.update();
  saveMaterialSceneCamera();
  resetRealtimePass();
}

function resetMatCamera() {
  setMatCameraView("front");
}

// Helper: Cập nhật cường độ Environment Map chuẩn vật lý PBR (Dielectric 1.25, Kim loại 1.6)
function updateMatEnvIntensity() {
  if (!mat3dSceneState.sphereMaterial) return;
  const m = mat3dSceneState.params.metalness || 0.0;
  const rw = mat3dSceneState.params.reflectionWeight !== undefined ? mat3dSceneState.params.reflectionWeight : 1.0;
  // Bề mặt phi kim (gỗ, đá, melamine, sơn bóng) phản xạ môi trường studio tự nhiên (1.25)
  // Khi tăng Metalness (m = 1), phản xạ tăng cường sắc nét (1.6)
  const baseIntensity = 1.25 + m * 0.35;
  mat3dSceneState.sphereMaterial.envMapIntensity = baseIntensity * rw;
  mat3dSceneState.sphereMaterial.needsUpdate = true;
  resetRealtimePass();
}

// 9. Nạp Preset 1-Click
function applyMatPreset(key) {
  const p = MAT_PRESETS[key];
  if (!p) return;

  document.querySelectorAll(".mat-preset-chip").forEach(c => c.classList.remove("active"));
  const chip = document.getElementById(`chipPreset${key.charAt(0).toUpperCase() + key.slice(1)}`);
  if (chip) chip.classList.add("active");

  // Gán giá trị
  mat3dSceneState.params.roughness = p.roughness;
  mat3dSceneState.params.glossiness = Math.round((1.0 - p.roughness) * 100) / 100;
  mat3dSceneState.params.ior = p.ior;
  mat3dSceneState.params.bumpAmount = p.bump;
  mat3dSceneState.params.metalness = p.metal;

  // Cập nhật DOM
  const rNum = document.getElementById("matRoughnessNum");
  const rSlider = document.getElementById("matRoughnessSlider");
  if (rNum && rSlider) {
    rNum.value = p.roughness;
    rSlider.value = p.roughness;
  }

  const iorNum = document.getElementById("matIorNum");
  const iorSlider = document.getElementById("matIorSlider");
  if (iorNum && iorSlider) {
    iorNum.value = p.ior;
    iorSlider.value = p.ior;
  }

  const bumpNum = document.getElementById("matBumpNum");
  const bumpSlider = document.getElementById("matBumpSlider");
  if (bumpNum && bumpSlider) {
    bumpNum.value = p.bump;
    bumpSlider.value = p.bump;
  }

  const metalNum = document.getElementById("matMetalNum");
  const metalSlider = document.getElementById("matMetalSlider");
  if (metalNum && metalSlider) {
    metalNum.value = p.metal;
    metalSlider.value = p.metal;
  }

  // Cập nhật Three.js Material
  if (mat3dSceneState.sphereMaterial) {
    mat3dSceneState.sphereMaterial.roughness = p.roughness;
    mat3dSceneState.sphereMaterial.ior = p.ior;
    mat3dSceneState.sphereMaterial.metalness = p.metal;
    const activeSurface = studioMatState.activeIdx >= 0
      ? resolveMaterialSurface(studioMatState.materials[studioMatState.activeIdx])
      : null;
    mat3dSceneState.sphereMaterial.normalScale.set(
      p.bump * (activeSurface?.normal_strength ?? 1), p.bump * (activeSurface?.normal_strength ?? 1)
    );
    mat3dSceneState.sphereMaterial.bumpScale = p.bump * (activeSurface?.height_amount ?? 1) * materialBumpDistanceMeters(
      studioMatState.materials[studioMatState.activeIdx]?.params || mat3dSceneState.params
    );
    updateMatEnvIntensity();
  }

  updateMatHUD();
}

// 10. Đồng bộ Sliders & Number Inputs
function syncMatSlider(sliderId, val) {
  const slider = document.getElementById(sliderId);
  if (slider) slider.value = val;
  if (sliderId === "matRoughnessSlider") handleMatRoughnessSlider(val);
  else if (sliderId === "matRefWeightSlider") handleMatRefWeightSlider(val);
  else if (sliderId === "matIorSlider") handleMatIorSlider(val);
  else if (sliderId === "matBumpSlider") handleMatBumpSlider(val);
  else if (sliderId === "matMetalSlider") handleMatMetalSlider(val);
}

function handleMatRoughnessSlider(val) {
  const num = parseFloat(val);
  mat3dSceneState.params.roughness = num;
  mat3dSceneState.params.glossiness = Math.round((1.0 - num) * 100) / 100;
  const numInput = document.getElementById("matRoughnessNum");
  if (numInput) numInput.value = num;

  if (mat3dSceneState.sphereMaterial) {
    mat3dSceneState.sphereMaterial.roughness = num;
    mat3dSceneState.sphereMaterial.needsUpdate = true;
  }
  updateMatHUD();
}

function handleMatRefWeightSlider(val) {
  const num = parseFloat(val);
  mat3dSceneState.params.reflectionWeight = num;
  const numInput = document.getElementById("matRefWeightNum");
  if (numInput) numInput.value = num;

  if (mat3dSceneState.sphereMaterial) {
    mat3dSceneState.sphereMaterial.reflectivity = num * 0.5;
    updateMatEnvIntensity();
  }
}

function handleMatIorSlider(val) {
  const num = parseFloat(val);
  mat3dSceneState.params.ior = num;
  const numInput = document.getElementById("matIorNum");
  if (numInput) numInput.value = num;

  if (mat3dSceneState.sphereMaterial) {
    mat3dSceneState.sphereMaterial.ior = num;
    mat3dSceneState.sphereMaterial.needsUpdate = true;
  }
  updateMatHUD();
}

function handleMatBumpSlider(val) {
  const num = parseFloat(val);
  mat3dSceneState.params.bumpAmount = num;
  const numInput = document.getElementById("matBumpNum");
  if (numInput) numInput.value = num;

  if (mat3dSceneState.sphereMaterial) {
    const active = studioMatState.materials[studioMatState.activeIdx];
    const surface = active ? resolveMaterialSurface(active) : null;
    mat3dSceneState.sphereMaterial.normalScale.set(
      num * (surface?.normal_strength ?? 1), num * (surface?.normal_strength ?? 1)
    );
    mat3dSceneState.sphereMaterial.bumpScale = num * (surface?.height_amount ?? 1) * materialBumpDistanceMeters(active?.params || mat3dSceneState.params);
    mat3dSceneState.sphereMaterial.needsUpdate = true;
  }
  updateMatHUD();
}

function handleMatMetalSlider(val) {
  const num = parseFloat(val);
  mat3dSceneState.params.metalness = num;
  const numInput = document.getElementById("matMetalNum");
  if (numInput) numInput.value = num;

  if (mat3dSceneState.sphereMaterial) {
    mat3dSceneState.sphereMaterial.metalness = num;
    updateMatEnvIntensity();
  }
  updateMatHUD();
}

function handleMatWorkflowChange(wf) {
  mat3dSceneState.params.workflow = wf;
  const lbl = document.getElementById("matRoughnessLabel");
  if (lbl) {
    lbl.textContent = wf === "roughness" ? "Roughness (Độ nhám):" : "Glossiness (Độ bóng):";
  }
}

function updateMatUV() {
  const params = mat3dSceneState.params || {};
  const active = studioMatState.materials[studioMatState.activeIdx];
  const u = Math.max(0.1, Math.min(12, Number(params.tiling_u ?? params.tilingU) || 1.0));
  const v = Math.max(0.1, Math.min(12, Number(params.tiling_v ?? params.tilingV) || 1.0));
  const rot = Number.isFinite(Number(params.rotation)) ? Number(params.rotation) : 0;
  const cropCenterU = Number(params.uv_crop_center_u ?? params.uvCropCenterU ?? 0.5);
  const cropCenterV = Number(params.uv_crop_center_v ?? params.uvCropCenterV ?? 0.5);
  const cropSizeU = Number(params.uv_crop_size_u ?? params.uvCropSizeU ?? 1);
  const cropSizeV = Number(params.uv_crop_size_v ?? params.uvCropSizeV ?? 1);
  mat3dSceneState.params.tilingU = u;
  mat3dSceneState.params.tilingV = v;
  mat3dSceneState.params.rotation = rot;
  mat3dSceneState.params.uvCropCenterU = cropCenterU;
  mat3dSceneState.params.uvCropCenterV = cropCenterV;
  mat3dSceneState.params.uvCropSizeU = cropSizeU;
  mat3dSceneState.params.uvCropSizeV = cropSizeV;
  const textures = [
    [mat3dSceneState.currentTexture, "base_color"],
    [mat3dSceneState.currentBumpMap, "height"],
    [mat3dSceneState.currentNormalMap, "normal"],
    [mat3dSceneState.currentNoiseMap, "noise"],
  ];
  for (const [texture, role] of textures) {
    if (texture) applyMaterialUvForRole(texture, active, role, "material");
  }
}

function resolveMaterialMapUV(material, role, geometryRole = "material") {
  if (!material || !window.MaterialSurfaceState) return null;
  const surface = resolveMaterialSurface(material);
  if (geometryRole === "material" && mat3dSceneState.sceneSpec?.material_response?.align_object_maps_to_normal &&
      surface.maps?.normal?.enabled) {
    const normalUv = window.MaterialSurfaceState.resolveMapUV(surface, "normal", geometryRole);
    const geometry = {};
    for (const mapRole of ["base_color", "height", "noise"]) {
      const map = surface.maps?.[mapRole];
      if (!map?.enabled) continue;
      const currentUv = window.MaterialSurfaceState.resolveMapUV(surface, mapRole, geometryRole);
      for (const axis of ["u", "v"]) {
        const key = `repeat_${axis}`;
        if (Object.prototype.hasOwnProperty.call(map.uv || {}, key) || !(currentUv[key] > 0)) continue;
        geometry[`${mapRole}_${key}`] = normalUv[key] / currentUv[key];
      }
    }
    surface.geometry_uv_defaults = {
      ...(surface.geometry_uv_defaults || {}),
      [geometryRole]: geometry,
    };
  }
  return window.MaterialSurfaceState.resolveMapUV(surface, role, geometryRole);
}

function alignSphereUvPolesToView() {
  const sphere = mat3dSceneState.sphereMesh;
  const camera = mat3dSceneState.camera;
  if (!sphere || !camera) return;
  if (!mat3dSceneState.sceneSpec?.material_response?.align_sphere_uv_poles_to_camera) {
    sphere.rotation.set(0, 0, 0);
    return;
  }
  const center = sphere.getWorldPosition(new THREE.Vector3());
  const viewDirection = camera.position.clone().sub(center).normalize();
  const worldUp = new THREE.Vector3(0, 1, 0);
  let poleAxis = worldUp.clone().addScaledVector(viewDirection, -worldUp.dot(viewDirection));
  if (poleAxis.lengthSq() < 1e-8) {
    const fallbackAxis = new THREE.Vector3(1, 0, 0);
    poleAxis = fallbackAxis.addScaledVector(viewDirection, -fallbackAxis.dot(viewDirection));
  }
  sphere.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), poleAxis.normalize());
  sphere.updateMatrixWorld(true);
}

function applyMaterialUvForRole(texture, material, role, geometryRole = "material") {
  if (!texture) return null;
  const uv = resolveMaterialMapUV(material, role, geometryRole);
  if (uv) {
    applyMaterialUvTransform(texture, uv);
    if (uv.uv_channel > 1) {
      mat3dSceneState.unsupportedUvChannelWarnings = mat3dSceneState.unsupportedUvChannelWarnings || new Set();
      const warningKey = `${role}:${uv.uv_channel}`;
      if (!mat3dSceneState.unsupportedUvChannelWarnings.has(warningKey)) {
        mat3dSceneState.unsupportedUvChannelWarnings.add(warningKey);
        showToast(`Preview realtime chưa hỗ trợ UV channel ${uv.uv_channel} cho map ${role}; Cycles/Corona sẽ báo khả năng áp dụng riêng.`);
      }
    }
  }
  else applyMaterialUvTransform(texture, activeMaterialSurfaceValues(), { textureScale: getActiveMaterialTextureScale() });
  return uv;
}

function activeMaterialSurfaceValues() {
  const active = studioMatState.materials[studioMatState.activeIdx];
  const params = active?.params || {};
  const numeric = (value, fallback) => Number.isFinite(Number(value)) ? Number(value) : fallback;
  return {
    tiling_u: numeric(params.tiling_u ?? params.tilingU, 1),
    tiling_v: numeric(params.tiling_v ?? params.tilingV, 1),
    rotation: numeric(params.rotation, 0),
    uv_crop_center_u: numeric(params.uv_crop_center_u ?? params.uvCropCenterU, 0.5),
    uv_crop_center_v: numeric(params.uv_crop_center_v ?? params.uvCropCenterV, 0.5),
    uv_crop_size_u: numeric(params.uv_crop_size_u ?? params.uvCropSizeU, 1),
    uv_crop_size_v: numeric(params.uv_crop_size_v ?? params.uvCropSizeV, 1),
    uv_channel: Math.max(1, Math.min(99, Math.trunc(numeric(params.uv_channel, 1)))),
    bump_distance_mm: numeric(params.bump_distance_mm, 0.8),
  };
}

function materialBumpDistanceMillimeters(params = {}) {
  const raw = Number(params.bump_distance_mm);
  if (Number.isFinite(raw) && raw >= 0 && raw <= 2) return raw;
  return 0.8;
}

function materialBumpDistanceMeters(params = {}) {
  return materialBumpDistanceMillimeters(params) / 1000;
}

function resolveMaterialSurface(material, sharedBump = studioMatState.sharedBump) {
  const api = window.MaterialSurfaceState;
  if (!api) throw new Error("Thiếu bộ quản lý map bề mặt vật liệu.");
  return api.resolveSurface(material, sharedBump || null);
}

function storeMaterialSurface(material, surface) {
  material.surface = window.MaterialSurfaceState.serializeSurface(surface);
  return material.surface;
}

function surfaceModeOptionMarkup(material, mode, selectedMode) {
  const surface = resolveMaterialSurface(material);
  const hasHeight = Boolean(surface.maps.height.available);
  const hasNormal = Boolean(surface.maps.normal.available);
  const labels = {
    flat: "Không dùng Bump / Normal",
    height: "Chỉ dùng Height / Bump",
    normal: "Chỉ dùng Normal",
    combined: "Kết hợp Height + Normal",
  };
  const disabled = mode === "height" ? !hasHeight
    : mode === "normal" ? !hasNormal
      : mode === "combined" ? !(hasHeight && hasNormal) : false;
  return `<option value="${mode}" ${selectedMode === mode ? "selected" : ""} ${disabled ? "disabled" : ""}>${labels[mode]}</option>`;
}

function updateMaterialSurfaceMode(idx, mode) {
  const material = studioMatState.materials[idx];
  if (!material) return false;
  try {
    window.MaterialSurfaceState.setMode(material, mode, studioMatState.sharedBump || null);
  } catch (error) {
    showToast(error?.message || "Không thể bật mode map đã chọn.");
    if (idx === studioMatState.activeIdx) syncActiveMaterialSurfaceControls(material);
    return false;
  }
  scheduleMaterialDocumentSave(material);
  const rowControl = document.getElementById(`matSurfaceMode_${idx}`);
  if (rowControl) rowControl.value = material.surface.mode;
  if (idx === studioMatState.activeIdx) {
    syncActiveMaterialSurfaceControls(material);
    previewMaterialIn3D(idx);
    queueAccurateMaterialPreview(250);
  }
  return true;
}

function updateActiveMaterialSurfaceStrength(field, value) {
  if (!["normal_strength", "height_amount"].includes(field)) return false;
  const material = studioMatState.materials[studioMatState.activeIdx];
  if (!material) return false;
  const number = Number(value);
  const status = document.getElementById("renderSettingsError");
  if (!Number.isFinite(number) || number < 0 || number > 1) {
    if (status) status.textContent = `${field === "normal_strength" ? "Normal strength" : "Height amount"} phải nằm trong khoảng 0–1.`;
    return false;
  }
  try {
    window.MaterialSurfaceState.setStrength(material, field, number, studioMatState.sharedBump || null);
  } catch (error) {
    if (status) status.textContent = error?.message || "Không cập nhật được thông số map bề mặt.";
    return false;
  }
  scheduleMaterialDocumentSave(material);
  syncActiveMaterialSurfaceControls(material);
  if (mat3dSceneState.sphereMaterial) {
    const overallBump = Number(material.params?.bump ?? 0.35);
    mat3dSceneState.sphereMaterial.normalScale.set(
      overallBump * material.surface.normal_strength,
      overallBump * material.surface.normal_strength
    );
    mat3dSceneState.sphereMaterial.bumpScale = overallBump * material.surface.height_amount * materialBumpDistanceMeters(material.params);
    mat3dSceneState.sphereMaterial.needsUpdate = true;
  }
  syncWoodCornerRoomMaterials();
  resetRealtimePass();
  queueAccurateMaterialPreview(250);
  if (status) status.textContent = "";
  return true;
}

function syncActiveMaterialSurfaceControls(material = studioMatState.materials[studioMatState.activeIdx]) {
  const params = material?.params || {};
  const values = activeMaterialSurfaceValues();
  if (material && material !== studioMatState.materials[studioMatState.activeIdx]) {
    values.tiling_u = Number(params.tiling_u ?? params.tilingU ?? 1);
    values.tiling_v = Number(params.tiling_v ?? params.tilingV ?? 1);
    values.rotation = Number(params.rotation ?? 0);
    values.uv_crop_center_u = Number(params.uv_crop_center_u ?? params.uvCropCenterU ?? 0.5);
    values.uv_crop_center_v = Number(params.uv_crop_center_v ?? params.uvCropCenterV ?? 0.5);
    values.uv_crop_size_u = Number(params.uv_crop_size_u ?? params.uvCropSizeU ?? 1);
    values.uv_crop_size_v = Number(params.uv_crop_size_v ?? params.uvCropSizeV ?? 1);
    values.bump_distance_mm = Number(params.bump_distance_mm ?? 0.8);
  }
  mat3dSceneState.params.tilingU = values.tiling_u;
  mat3dSceneState.params.tilingV = values.tiling_v;
  mat3dSceneState.params.rotation = values.rotation;
  mat3dSceneState.params.uvCropCenterU = values.uv_crop_center_u;
  mat3dSceneState.params.uvCropCenterV = values.uv_crop_center_v;
  mat3dSceneState.params.uvCropSizeU = values.uv_crop_size_u;
  mat3dSceneState.params.uvCropSizeV = values.uv_crop_size_v;
  if (material && window.MaterialSurfaceState) {
    try {
      const surface = resolveMaterialSurface(material);
      const modeControl = document.getElementById("matSurfaceMode");
      if (modeControl) {
        modeControl.value = surface.mode;
        for (const option of modeControl.options) {
          const hasHeight = surface.maps.height.available;
          const hasNormal = surface.maps.normal.available;
          option.disabled = option.value === "height" ? !hasHeight
            : option.value === "normal" ? !hasNormal
              : option.value === "combined" ? !(hasHeight && hasNormal) : false;
        }
      }
      const normalControl = document.getElementById("matNormalStrength");
      if (normalControl) {
        normalControl.value = surface.normal_strength;
        normalControl.disabled = !surface.maps.normal.available;
      }
      const heightControl = document.getElementById("matHeightAmount");
      if (heightControl) {
        heightControl.value = surface.height_amount;
        heightControl.disabled = !surface.maps.height.available;
      }
      const rowModeControl = document.getElementById(`matSurfaceMode_${studioMatState.materials.indexOf(material)}`);
      if (rowModeControl) rowModeControl.value = surface.mode;
    } catch (_) {
      // The document API reports malformed persisted surface settings; keep the
      // remaining UV controls usable while the material error is surfaced later.
    }
  }
  [
    ["matBumpDistanceMm", values.bump_distance_mm],
  ].forEach(([id, value]) => {
    const control = document.getElementById(id);
    if (control) control.value = String(value);
  });
  syncActiveMaterialUVControls(material);
  updateMatUV();
}

function syncActiveMaterialUVControls(material = studioMatState.materials[studioMatState.activeIdx]) {
  const target = document.getElementById("matUvTarget")?.value || "global";
  const useOverride = document.getElementById("matUseUvOverride");
  const overrideWrap = document.getElementById("matUvOverrideWrap");
  const uvFieldIds = ["matTilingU", "matTilingV", "matRotation", "matCropCenterU", "matCropCenterV", "matCropSizeU", "matCropSizeV", "matUvChannel"];
  let values = activeMaterialSurfaceValues();
  let hasOverride = false;
  if (material && target !== "global" && window.MaterialSurfaceState) {
    try {
      const surface = resolveMaterialSurface(material);
      const resolved = window.MaterialSurfaceState.resolveMapUV(surface, target, "material");
      const textureScale = Number(surface.default_uv?.texture_scale ?? 1);
      values = {
        tiling_u: resolved.repeat_u * textureScale,
        tiling_v: resolved.repeat_v * textureScale,
        rotation: resolved.rotation_degrees,
        uv_crop_center_u: resolved.crop_center_u,
        uv_crop_center_v: resolved.crop_center_v,
        uv_crop_size_u: resolved.crop_size_u,
        uv_crop_size_v: resolved.crop_size_v,
        uv_channel: resolved.uv_channel,
      };
      hasOverride = Object.keys(surface.maps[target]?.uv || {}).length > 0;
    } catch (_) {
      hasOverride = false;
    }
  }
  if (target === "global" && material?.params) {
    const params = material.params;
    values = {
      tiling_u: Number(params.tiling_u ?? params.tilingU ?? 1),
      tiling_v: Number(params.tiling_v ?? params.tilingV ?? 1),
      rotation: Number(params.rotation ?? 0),
      uv_crop_center_u: Number(params.uv_crop_center_u ?? params.uvCropCenterU ?? 0.5),
      uv_crop_center_v: Number(params.uv_crop_center_v ?? params.uvCropCenterV ?? 0.5),
      uv_crop_size_u: Number(params.uv_crop_size_u ?? params.uvCropSizeU ?? 1),
      uv_crop_size_v: Number(params.uv_crop_size_v ?? params.uvCropSizeV ?? 1),
      uv_channel: Number(params.uv_channel ?? 1),
    };
  }
  if (overrideWrap) overrideWrap.style.display = target === "global" ? "none" : "";
  if (useOverride) {
    useOverride.checked = target === "global" ? false : hasOverride;
    useOverride.disabled = target === "global" || !material;
  }
  const fieldsEnabled = target === "global" || hasOverride;
  for (const id of uvFieldIds) {
    const control = document.getElementById(id);
    if (control) control.disabled = !fieldsEnabled;
  }
  const fields = [
    ["matTilingU", values.tiling_u], ["matTilingV", values.tiling_v], ["matRotation", values.rotation],
    ["matCropCenterU", values.uv_crop_center_u], ["matCropCenterV", values.uv_crop_center_v],
    ["matCropSizeU", values.uv_crop_size_u], ["matCropSizeV", values.uv_crop_size_v],
    ["matUvChannel", values.uv_channel],
  ];
  for (const [id, value] of fields) {
    const control = document.getElementById(id);
    if (control && Number.isFinite(Number(value))) control.value = String(value);
  }
}

function updateActiveMaterialUVFromControls() {
  const active = studioMatState.materials[studioMatState.activeIdx];
  if (!active) return false;
  const read = (id, fallback, minimum, maximum) => {
    const control = document.getElementById(id);
    const value = Number(control?.value ?? fallback);
    if (!Number.isFinite(value) || value < minimum || value > maximum) {
      throw new Error(id + " phải nằm trong khoảng " + minimum + "–" + maximum + ".");
    }
    return value;
  };
  try {
    const target = document.getElementById("matUvTarget")?.value || "global";
    if (target !== "global" && !document.getElementById("matUseUvOverride")?.checked) return true;
    const tilingU = read("matTilingU", 1, 0.1, 12);
    const tilingV = read("matTilingV", 1, 0.1, 12);
    const rotation = read("matRotation", 0, -180, 180);
    const cropCenterU = read("matCropCenterU", 0.5, 0, 1);
    const cropCenterV = read("matCropCenterV", 0.5, 0, 1);
    const cropSizeU = read("matCropSizeU", 1, 0.05, 1);
    const cropSizeV = read("matCropSizeV", 1, 0.05, 1);
    const uvChannel = read("matUvChannel", 1, 1, 99);
    if (!Number.isInteger(uvChannel)) throw new Error("Kênh UV phải là số nguyên từ 1 đến 99.");
    if (cropCenterU < cropSizeU / 2 || cropCenterU > 1 - cropSizeU / 2
      || cropCenterV < cropSizeV / 2 || cropCenterV > 1 - cropSizeV / 2) {
      throw new Error("Vùng ảnh phải nằm trọn trong map. Hãy giảm kích thước trước khi đổi tâm.");
    }
    const uv = {
      repeat_u: tilingU, repeat_v: tilingV, rotation_degrees: rotation,
      crop_center_u: cropCenterU, crop_center_v: cropCenterV,
      crop_size_u: cropSizeU, crop_size_v: cropSizeV, uv_channel: uvChannel,
    };
    active.params = active.params || {};
    if (target === "global") {
      active.params.tiling_u = tilingU;
      active.params.tiling_v = tilingV;
      active.params.rotation = rotation;
      active.params.uv_crop_center_u = cropCenterU;
      active.params.uv_crop_center_v = cropCenterV;
      active.params.uv_crop_size_u = cropSizeU;
      active.params.uv_crop_size_v = cropSizeV;
      active.params.uv_channel = uvChannel;
      mat3dSceneState.params.tilingU = tilingU;
      mat3dSceneState.params.tilingV = tilingV;
      mat3dSceneState.params.rotation = rotation;
      mat3dSceneState.params.uvCropCenterU = cropCenterU;
      mat3dSceneState.params.uvCropCenterV = cropCenterV;
      mat3dSceneState.params.uvCropSizeU = cropSizeU;
      mat3dSceneState.params.uvCropSizeV = cropSizeV;
    } else {
      const surface = resolveMaterialSurface(active);
      surface.maps[target].uv = uv;
      storeMaterialSurface(active, surface);
    }
    syncActiveMaterialUVControls(active);
    updateMatUV();
    scheduleMaterialDocumentSave(active);
    resetRealtimePass();
    queueAccurateMaterialPreview(300);
    const error = document.getElementById("renderSettingsError");
    if (error) error.textContent = "";
    return true;
  } catch (error) {
    const status = document.getElementById("renderSettingsError");
    if (status) status.textContent = error.message || "Thông số UV không hợp lệ.";
    return false;
  }
}

function toggleActiveMaterialUVOverride(enabled) {
  const active = studioMatState.materials[studioMatState.activeIdx];
  const target = document.getElementById("matUvTarget")?.value || "global";
  if (!active || target === "global") return false;
  if (enabled) return updateActiveMaterialUVFromControls();
  try {
    const surface = resolveMaterialSurface(active);
    surface.maps[target].uv = {};
    storeMaterialSurface(active, surface);
    scheduleMaterialDocumentSave(active);
    syncActiveMaterialUVControls(active);
    updateMatUV();
    resetRealtimePass();
    queueAccurateMaterialPreview(300);
    return true;
  } catch (error) {
    const status = document.getElementById("renderSettingsError");
    if (status) status.textContent = error.message || "Không thể xóa UV riêng của map.";
    return false;
  }
}

function updateActiveMaterialBumpDistance(value) {
  const active = studioMatState.materials[studioMatState.activeIdx];
  if (!active) return false;
  const distance = Number(value);
  const status = document.getElementById("renderSettingsError");
  if (!Number.isFinite(distance) || distance < 0 || distance > 2) {
    if (status) status.textContent = "Độ cao bump phải nằm trong khoảng 0–2 mm.";
    return false;
  }
  active.params = active.params || {};
  active.params.bump_distance_mm = distance;
  try {
    const surface = resolveMaterialSurface(active);
    storeMaterialSurface(active, { ...surface, height_distance_mm: distance });
  } catch (error) {
    if (status) status.textContent = error?.message || "Không cập nhật được độ cao bump.";
    return false;
  }
  scheduleMaterialDocumentSave(active);
  resetRealtimePass();
  queueAccurateMaterialPreview(300);
  if (status) status.textContent = "";
  return true;
}

function resetActiveMaterialUVSettings() {
  const active = studioMatState.materials[studioMatState.activeIdx];
  const target = document.getElementById("matUvTarget")?.value || "global";
  if (active && target !== "global") {
    try {
      const surface = resolveMaterialSurface(active);
      surface.maps[target].uv = {};
      storeMaterialSurface(active, surface);
      scheduleMaterialDocumentSave(active);
      syncActiveMaterialUVControls(active);
      updateMatUV();
      resetRealtimePass();
      queueAccurateMaterialPreview(300);
    } catch (error) {
      const status = document.getElementById("renderSettingsError");
      if (status) status.textContent = error.message || "Không thể khôi phục UV map.";
    }
    return;
  }
  const distance = isWoodMaterialScenePreset(mat3dSceneState.scenePreset) ? 0.4 : 0.8;
  [
    ["matTilingU", 1], ["matTilingV", 1], ["matRotation", 0],
    ["matCropCenterU", 0.5], ["matCropCenterV", 0.5],
    ["matCropSizeU", 1], ["matCropSizeV", 1], ["matUvChannel", 1], ["matBumpDistanceMm", distance],
  ].forEach(([id, value]) => {
    const control = document.getElementById(id);
    if (control) control.value = String(value);
  });
  updateActiveMaterialUVFromControls();
  updateActiveMaterialBumpDistance(distance);
}

function applyLongGrainPreset21006() {
  const active = studioMatState.materials[studioMatState.activeIdx];
  const preset = window.MATERIAL_UV_PRESETS?.long_grain_21006;
  if (!active || !preset) return false;

  active.params = active.params || {};
  Object.assign(active.params, preset);
  syncActiveMaterialSurfaceControls(active);
  updateActiveMaterialBumpDistance(preset.bump_distance_mm);
  changeMaterialPreviewModel("product_ring");
  showToast("🪵 Đã áp dụng UV vân dài và mẫu vỏ vòng 21006; bạn có thể chỉnh UV bên trên.");
  return true;
}

function getActiveMaterialTextureScale() {
  const idx = studioMatState.activeIdx;
  const value = idx >= 0
    ? Number(studioMatState.materials[idx]?.params?.texture_scale)
    : Number(mat3dSceneState.params.textureScale);
  return Math.max(1, Math.min(3, Number.isFinite(value) ? value : 1));
}

function updateActiveMaterialTextureScale(value) {
  const scale = Math.round(Math.max(1, Math.min(3, Number(value) || 1)) * 10) / 10;
  mat3dSceneState.params.textureScale = scale;
  const active = studioMatState.materials[studioMatState.activeIdx];
  if (active) {
    active.params = active.params || {};
    active.params.texture_scale = scale;
    scheduleMaterialDocumentSave(active);
  }
  const select = document.getElementById("selTextureScale");
  if (select) select.value = scale.toFixed(1);
  updateMatUV();
  resetRealtimePass();
  showToast(`🪵 Scale vân ${scale.toFixed(1)}x • vân gỗ lớn ${scale.toFixed(1)} lần`);
}

function handleRendTargetChange() {
  const checked = document.querySelector("input[name='matRendererTarget']:checked");
  if (checked) {
    mat3dSceneState.params.rendererTarget = checked.value;
    document.querySelectorAll(".mat-rend-card").forEach(c => c.classList.remove("selected"));
    checked.closest(".mat-rend-card").classList.add("selected");
  }
}

function updateMatHUD() {
  const hudName = document.getElementById("hudMatName");
  const nameInput = document.getElementById("matNameInput");
  if (hudName && nameInput) hudName.textContent = nameInput.value;

  const hudR = document.getElementById("hudRoughnessVal");
  if (hudR) hudR.textContent = mat3dSceneState.params.roughness;

  const hudIor = document.getElementById("hudIorVal");
  if (hudIor) hudIor.textContent = mat3dSceneState.params.ior;

  const hudBump = document.getElementById("hudBumpVal");
  if (hudBump) hudBump.textContent = mat3dSceneState.params.bumpAmount;
}

// ==============================================================================
// STUDIO VẬT LIỆU 3D ĐA PHẦN MỀM (3DS MAX / SKETCHUP / D5 RENDER)
// ==============================================================================

const studioMatState = {
  materials: [],
  activeIdx: -1,
  sharedBump: null,
  targetRenderers: {
    corona: true,
    vray_3dsmax: false,
    sketchup: false,
    d5: false
  },
  globalNoiseTarget: "refraction" // Mặc định nối vào Refraction Amount theo ảnh 1 của user
};

const materialPersistenceClient = window.MaterialDocumentPersistence?.MaterialDocumentPersistence
  ? new window.MaterialDocumentPersistence.MaterialDocumentPersistence(window.fetch.bind(window), {
    debounceMs: 350,
    onConflict: (material, detail) => showToast(detail.local_draft
      ? `⚠️ Bản nháp cục bộ của ${material.id} còn được giữ trong trình duyệt, nhưng dữ liệu máy chủ đã sang revision ${detail.current_revision ?? "?"}; hãy đối chiếu trước khi nhập lại.`
      : `⚠️ Vật liệu ${material.id} đã đổi ở phiên khác (revision ${detail.current_revision ?? "?"}). Hãy quét lại trước khi sửa tiếp.`),
    onError: (material, error) => showToast(`⚠️ Không lưu được vật liệu ${material.id}: ${error.message || error}`),
    onDraftError: (material, error) => console.warn(`Không lưu được bản nháp vật liệu ${material.id} vào trình duyệt:`, error)
  })
  : null;

function scheduleMaterialDocumentSave(material) {
  if (materialPersistenceClient && material) materialPersistenceClient.schedule(material);
}

if (materialPersistenceClient && typeof window.addEventListener === "function") {
  window.addEventListener("pagehide", () => {
    void materialPersistenceClient.flushAll();
  });
  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") void materialPersistenceClient.flushAll();
    });
  }
}

// 1. Quét thư mục ảnh vân mẫu
async function scanMaterialFolderAction(silent = false) {
  const input = document.getElementById("inputMatFolderScan");
  const folderPath = input ? input.value.trim() : "";
  if (!folderPath) {
    if (!silent) showToast("⚠️ Vui lòng nhập đường dẫn thư mục ảnh!");
    return;
  }

  if (!silent) showToast("🔍 Đang quét thư mục ảnh vân mẫu...");

  try {
    if (materialPersistenceClient) await materialPersistenceClient.flushAll();
    const formData = new FormData();
    formData.append("folder_path", folderPath);
    const res = await fetch("/api/material/scan-folder", {
      method: "POST",
      body: formData
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Không thể quét thư mục");
    }

    const data = await res.json();
    await applyMaterialFolderScanResult(data, { input, silent });
  } catch (err) {
    console.error("Lỗi scan folder:", err);
    if (!silent) {
      alert(`Lỗi quét thư mục: ${err.message}`);
    }
  }
}

async function applyMaterialFolderScanResult(data, { input = null, silent = false, sourceFolderName = "" } = {}) {
  if (!data?.success) throw new Error(data?.error || "Thư mục không tồn tại");

  // Tự động chuẩn hóa lại đường dẫn thực tế trên ô input
  if (data.folder_path && input) input.value = data.folder_path;

  studioMatState.sharedBump = data.shared_bump || null;
  const mergeSaved = window.MaterialDocumentPersistence?.mergeScannedMaterials;
  studioMatState.materials = typeof mergeSaved === "function"
    ? mergeSaved(data.materials || [], data.saved_documents || [], {
      defaultBumpDistanceMm: isWoodMaterialScenePreset(mat3dSceneState.scenePreset) ? 0.4 : 0.8,
      sharedBump: studioMatState.sharedBump,
    })
    : (data.materials || []);
  if (materialPersistenceClient) {
    await materialPersistenceClient.rebaseFromServer(studioMatState.materials);
    const draftRecovery = await materialPersistenceClient.restorePendingDrafts(studioMatState.materials);
    if (draftRecovery.restored > 0) {
      showToast(`↩️ Đã khôi phục ${draftRecovery.restored} bản nháp vật liệu chưa kịp đồng bộ.`);
    }
  }
  const badgeBump = document.getElementById("badgeSharedBump");
  const lblSharedBump = document.getElementById("lblSharedBumpName");
  if (badgeBump && lblSharedBump) {
    if (data.shared_bump && data.shared_bump.name) {
      lblSharedBump.textContent = data.shared_bump.name;
      badgeBump.style.display = "inline-flex";
    } else {
      badgeBump.style.display = "none";
    }
  }

  renderMaterialTable();
  if (studioMatState.materials.length > 0) {
    previewMaterialIn3D(0);
    const sourceLabel = sourceFolderName ? ` từ thư mục "${sourceFolderName}"` : "";
    showToast(`🎉 Tìm thấy ${studioMatState.materials.length} nhóm vật liệu${sourceLabel}!`);
  } else if (!silent) {
    showToast("ℹ️ Không tìm thấy ảnh hợp lệ trong thư mục này");
  }
}

function escapeMaterialHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[character]);
}

function materialNumber(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

// 2. Render bảng danh sách vật liệu dạng thẻ ma trận thu gọn (Compact Table)
function renderMaterialTable() {
  const tbody = document.getElementById("matTableBody");
  const emptyState = document.getElementById("matEmptyScanState");
  const totalCountEl = document.getElementById("matTotalCount");
  const selCountEl = document.getElementById("matSelectedCount");

  if (!tbody) return;

  const total = studioMatState.materials.length;
  if (totalCountEl) totalCountEl.textContent = total;

  if (total === 0) {
    tbody.innerHTML = "";
    if (emptyState) emptyState.style.display = "flex";
    if (selCountEl) selCountEl.textContent = "0";
    updateExportSummaryBar();
    return;
  }

  if (emptyState) emptyState.style.display = "none";

  let selectedCount = 0;
  tbody.innerHTML = "";

  studioMatState.materials.forEach((mat, idx) => {
    if (mat.selected) selectedCount++;
    const tr = document.createElement("tr");
    tr.id = `matRow_${idx}`;
    if (idx === studioMatState.activeIdx) tr.classList.add("active-preview");

    // Click vào dòng để soi 3D
    tr.onclick = (e) => {
      if (["INPUT", "BUTTON", "SELECT", "LABEL"].includes(e.target.tagName)) return;
      previewMaterialIn3D(idx);
    };

    // Thumb Base Color
    const baseColorThumbUrl = mat.base_color && mat.base_color.path
      ? `/api/material/thumbnail?path=${encodeURIComponent(mat.base_color.path)}`
      : "";

    // Thumb Bump
    const bumpThumbUrl = mat.bump && mat.bump.path
      ? `/api/material/thumbnail?path=${encodeURIComponent(mat.bump.path)}`
      : "";

    const normalThumbUrl = mat.normal && mat.normal.path
      ? `/api/material/thumbnail?path=${encodeURIComponent(mat.normal.path)}`
      : "";

    // Thumb Noise
    const noiseThumbUrl = mat.noise && mat.noise.path
      ? `/api/material/thumbnail?path=${encodeURIComponent(mat.noise.path)}`
      : "";

    const noiseTarget = mat.params.noise_target || "refraction";
    const coronaModel = mat.params.corona_model || "physical";
    const surfaceState = resolveMaterialSurface(mat);
    const sourceDirectory = mat.source?.relative_dir && mat.source.relative_dir !== "."
      ? `${mat.source.root_name || ""}/${mat.source.relative_dir}`
      : (mat.source?.root_name || "Nguồn chưa xác định");
    const escapedId = escapeMaterialHtml(mat.display_code || mat.source?.display_code || mat.id);
    const escapedSourceDirectory = escapeMaterialHtml(sourceDirectory);
    const escapedName = escapeMaterialHtml(mat.custom_name);
    const baseMapName = escapeMaterialHtml(mat.base_color?.name || "Không có");
    const bumpMapName = escapeMaterialHtml(mat.bump?.name || "Không có");
    const normalMapName = escapeMaterialHtml(mat.normal?.name || "Không có");
    const noiseMapName = escapeMaterialHtml(mat.noise?.name || "Chưa có Noise map");

    tr.innerHTML = `
      <td style="text-align: center;" onclick="event.stopPropagation()">
        <input type="checkbox" ${mat.selected ? "checked" : ""} onchange="toggleMatRowSelected(${idx}, this.checked)" style="accent-color: #f59e0b; width: 16px; height: 16px; cursor: pointer;">
      </td>
      <td>
        <span class="mat-id-badge" title="Thư mục nguồn: ${escapedSourceDirectory}">${escapedId}</span>
      </td>
      <td onclick="event.stopPropagation()">
        <input type="text" class="mat-row-name-input" value="${escapedName}" oninput="updateMatCustomName(${idx}, this.value)" title="Tên vật liệu khi xuất (Có thể chỉnh riêng)">
      </td>
      <td style="text-align: center;">
        <div class="mat-cell-thumb-wrap" onclick="event.stopPropagation(); openMatMapModal(${idx}, 'base_color')" title="Click phóng to & đổi ảnh - Màu Gốc: ${baseMapName} (${mat.base_color.size_mb} MB)">
          ${baseColorThumbUrl ? `<img src="${baseColorThumbUrl}" loading="lazy" alt="Base">` : `<span class="mat-cell-empty-badge">Trống</span>`}
        </div>
      </td>
      <td style="text-align: center;">
        <div class="mat-cell-thumb-wrap" onclick="event.stopPropagation(); openMatMapModal(${idx}, 'bump')" title="Bump height: ${bumpMapName} ${mat.bump.is_shared ? '(Dùng chung)' : ''}">
          ${bumpThumbUrl ? `<img src="${bumpThumbUrl}" loading="lazy" alt="Bump height">` : `<span class="mat-cell-empty-badge">Trống</span>`}
        </div>
      </td>
      <td style="text-align: center;">
        <div class="mat-cell-thumb-wrap" onclick="event.stopPropagation(); openMatMapModal(${idx}, 'normal')" title="Tangent-space Normal: ${normalMapName}">
          ${normalThumbUrl ? `<img src="${normalThumbUrl}" loading="lazy" alt="Normal">` : `<span class="mat-cell-empty-badge">Trống</span>`}
        </div>
      </td>
      <td style="text-align: center;">
        <div class="mat-cell-thumb-wrap" onclick="event.stopPropagation(); openMatMapModal(${idx}, 'noise')" title="Noise scalar: ${noiseMapName}">
          ${noiseThumbUrl ? `<img src="${noiseThumbUrl}" loading="lazy" alt="Noise">` : `<span class="mat-cell-empty-badge">Trống</span>`}
        </div>
      </td>
      <td onclick="event.stopPropagation()">
        <select class="mat-cell-wire-select" onchange="updateMatNoiseTarget(${idx}, this.value)" title="Cổng nối Map 3 cho vật liệu ${escapedId}">
          <option value="refraction" ${noiseTarget === "refraction" ? "selected" : ""}>🔌 Refraction Amount</option>
          <option value="roughness" ${noiseTarget === "roughness" ? "selected" : ""}>🔌 Base Roughness</option>
          <option value="ior" ${noiseTarget === "ior" ? "selected" : ""}>🔌 Base IOR</option>
          <option value="displacement" ${noiseTarget === "displacement" ? "selected" : ""}>🔌 Displacement</option>
          <option value="opacity" ${noiseTarget === "opacity" ? "selected" : ""}>🔌 Opacity</option>
          <option value="none" ${noiseTarget === "none" ? "selected" : ""}>❌ Không nối</option>
        </select>
      </td>
      <td onclick="event.stopPropagation()">
        <input type="number" class="mat-cell-num" value="${(Number.isFinite(Number(mat.params.level)) ? Number(mat.params.level) : 1.0).toFixed(2)}" min="0" max="1" step="0.05" oninput="updateMatParamItem(${idx}, 'level', this.value)" title="Cường độ Map Gốc (Level 0 - 1)">
      </td>
      <td onclick="event.stopPropagation()">
        <input type="number" class="mat-cell-num" value="${(Number.isFinite(Number(mat.params.roughness)) ? Number(mat.params.roughness) : 0.30).toFixed(2)}" min="0" max="1" step="0.01" oninput="updateMatParamItem(${idx}, 'roughness', this.value)" title="Độ nhám mờ (Physical Roughness / Legacy Glossiness tương đương)">
      </td>
      <td onclick="event.stopPropagation()">
        <input type="number" class="mat-cell-num" value="${(Number.isFinite(Number(mat.params.bump)) ? Number(mat.params.bump) : 0.35).toFixed(2)}" min="0" max="1" step="0.01" oninput="updateMatParamItem(${idx}, 'bump', this.value)" title="Cường độ Bump (0 - 1)">
      </td>
      <td onclick="event.stopPropagation()">
        <input type="number" class="mat-cell-num" value="${Math.max(0, Math.min(3, materialNumber(mat.params.ior, 1.52))).toFixed(2)}" min="0" max="3" step="0.01" oninput="updateMatParamItem(${idx}, 'ior', this.value)" title="IOR theo vật liệu; giá trị dưới 1 có thể không mang ý nghĩa điện môi thông thường">
      </td>
      <td style="text-align: center;" onclick="event.stopPropagation()">
        <button type="button" class="btn-mat-expand" id="btnExpand_${idx}" onclick="toggleMaterialDrawer(${idx}, event)" title="Bấm để mở rộng toàn bộ thông số nâng cao theo 3ds Max">
          ▼
        </button>
      </td>
      <td style="text-align: center;" onclick="event.stopPropagation()">
        <button type="button" class="btn-row-3d ${idx === studioMatState.activeIdx ? 'active' : ''}" id="btn3d_${idx}" onclick="previewMaterialIn3D(${idx})" title="Nhấn để xem trước vật liệu này trên quả cầu 3D">
          👁️ 3D
        </button>
      </td>
    `;
    tbody.appendChild(tr);

    // Hàng con mở rộng (Drawer) hiển thị trọn bộ thông số nâng cao 3ds Max CoronaPhysicalMtl
    const trDrawer = document.createElement("tr");
    trDrawer.id = `matDrawer_${idx}`;
    trDrawer.className = "mat-drawer-row";
    trDrawer.style.display = "none";
    trDrawer.innerHTML = `
      <td colspan="14">
        <div class="mat-drawer-content">
          <div class="drawer-header">
            <strong>⚙️ THÔNG SỐ CORONA (${escapedId} • ${escapedName})</strong>
            <label class="drawer-model-select">Loại vật liệu:
              <select class="drawer-select" onchange="updateMatCoronaModel(${idx}, this.value)" aria-label="Loại vật liệu Corona">
                <option value="physical" ${coronaModel === "physical" ? "selected" : ""}>Corona Physical</option>
                <option value="legacy" ${coronaModel === "legacy" ? "selected" : ""}>Corona Legacy</option>
              </select>
            </label>
            <label class="drawer-model-select">Kết nối Bump / Normal:
              <select id="matSurfaceMode_${idx}" class="drawer-select" onchange="updateMaterialSurfaceMode(${idx}, this.value)" aria-label="Chế độ map bề mặt">
                ${["flat", "height", "normal", "combined"].map(mode => surfaceModeOptionMarkup(mat, mode, surfaceState.mode)).join("")}
              </select>
            </label>
            <span class="drawer-sub" id="matCoronaModelLabel_${idx}">${coronaModel === "physical" ? "Corona Physical" : "Corona Legacy"} • IOR workflow • các thông số/cổng map sẽ được xuất theo loại vật liệu</span>
          </div>

          <div class="drawer-params-grid">
            <!-- Nhóm 1: Preset & Kim loại -->
            <div class="drawer-param-card">
              <div class="param-card-title">1. Basic Options & Metalness</div>
              <div class="param-input-row">
                <label>Apply Preset:</label>
                <select class="drawer-select" onchange="updateMatAdvParam(${idx}, 'preset', this.value)">
                  <option value="default" ${mat.params.preset === 'default' ? 'selected' : ''}>Default</option>
                  <option value="wood" ${mat.params.preset === 'wood' ? 'selected' : ''}>Wood (Gỗ Melamine)</option>
                  <option value="plastic" ${mat.params.preset === 'plastic' ? 'selected' : ''}>Plastic (Nhựa)</option>
                  <option value="glass" ${mat.params.preset === 'glass' ? 'selected' : ''}>Glass (Kính)</option>
                  <option value="metal" ${mat.params.preset === 'metal' ? 'selected' : ''}>Metal (Kim loại)</option>
                </select>
              </div>
              <div class="param-input-row">
                <label>Metalness:</label>
                <select class="drawer-select" onchange="updateMatAdvParam(${idx}, 'metalness', parseFloat(this.value))">
                  <option value="0.0" ${mat.params.metalness == 0 ? 'selected' : ''}>Non-metal (Phi kim 0.0)</option>
                  <option value="1.0" ${mat.params.metalness == 1 ? 'selected' : ''}>Metal (Kim loại 1.0)</option>
                </select>
              </div>
              <div class="param-input-row">
                <label class="drawer-chk-lbl">
                  <input type="checkbox" ${mat.params.thin_shell ? 'checked' : ''} onchange="updateMatAdvParam(${idx}, 'thin_shell', this.checked)">
                  Thin shell (no inside)
                </label>
              </div>
            </div>

            <!-- Nhóm 2: Anisotropy & Translucency -->
            <div class="drawer-param-card">
              <div class="param-card-title">2. Anisotropy & Translucency</div>
              <div class="param-input-row">
                <label>Anisotropy Amount:</label>
                <input type="number" class="drawer-num" value="${materialNumber(mat.params.anisotropy, 0.0)}" min="0" max="1" step="0.05" oninput="updateMatAdvParam(${idx}, 'anisotropy', parseFloat(this.value))">
              </div>
              <div class="param-input-row">
                <label>Aniso Rotation:</label>
                <input type="number" class="drawer-num" value="${materialNumber(mat.params.aniso_rot, 0.0)}" min="0" max="360" step="5" oninput="updateMatAdvParam(${idx}, 'aniso_rot', parseFloat(this.value))">
                <span style="font-size: 10px; color: #94a3b8;">deg</span>
              </div>
              <div class="param-input-row">
                <label>Translucency Frac:</label>
                <input type="number" class="drawer-num" value="${materialNumber(mat.params.translucency, 0.0)}" min="0" max="1" step="0.05" oninput="updateMatAdvParam(${idx}, 'translucency', parseFloat(this.value))">
              </div>
            </div>

            <!-- Nhóm 3: Refraction & Caustics -->
            <div class="drawer-param-card">
              <div class="param-card-title">3. Refraction (Khúc Xạ)</div>
              <div class="param-input-row">
                <label>Refract Amount:</label>
                <input type="number" class="drawer-num" value="${materialNumber(mat.params.refract_amount, 0.0)}" min="0" max="1" step="0.05" oninput="updateMatAdvParam(${idx}, 'refract_amount', parseFloat(this.value))">
              </div>
              <div class="param-input-row">
                <label>Dispersion:</label>
                <input type="number" class="drawer-num" value="${materialNumber(mat.params.dispersion, 40.0)}" min="10" max="100" step="1" oninput="updateMatAdvParam(${idx}, 'dispersion', parseFloat(this.value))">
              </div>
              <div class="param-input-row">
                <label class="drawer-chk-lbl">
                  <input type="checkbox" ${mat.params.caustics ? 'checked' : ''} onchange="updateMatAdvParam(${idx}, 'caustics', this.checked)">
                  Caustics (slow)
                </label>
              </div>
            </div>

            <!-- Nhóm 4: Clearcoat & Opacity -->
            <div class="drawer-param-card">
              <div class="param-card-title">4. Clearcoat & Opacity</div>
              <div class="param-input-row">
                <label>Clearcoat Amount:</label>
                <input type="number" class="drawer-num" value="${materialNumber(mat.params.clearcoat, 0.0)}" min="0" max="1" step="0.05" oninput="updateMatAdvParam(${idx}, 'clearcoat', parseFloat(this.value))">
              </div>
              <div class="param-input-row">
                <label>Clearcoat Rough:</label>
                <input type="number" class="drawer-num" value="${materialNumber(mat.params.clearcoat_rough, 0.0)}" min="0" max="1" step="0.05" oninput="updateMatAdvParam(${idx}, 'clearcoat_rough', parseFloat(this.value))">
              </div>
              <div class="param-input-row">
                <label>Opacity Level:</label>
                <input type="number" class="drawer-num" value="${materialNumber(mat.params.opacity, 1.0)}" min="0" max="1" step="0.05" oninput="updateMatAdvParam(${idx}, 'opacity', parseFloat(this.value))">
              </div>
            </div>

            <!-- Nhóm 5: Sơ đồ nối Map chi tiết -->
            <div class="drawer-param-card wire-map-card">
              <div class="param-card-title">🔗 Sơ Đồ Đường Nối Map Vào Node Corona (Chỉnh Chi Tiết Cho Vật Liệu Này)</div>
              <div class="wire-map-flow">
                <div class="wire-flow-item">
                  <span class="wire-flow-src">📷 Map 1 (Màu Gốc):</span>
                  <span class="wire-arrow">➔</span>
                  <span class="wire-flow-dst">CoronaBitmap ➔ <strong>baseTexmap</strong></span>
                </div>
                <div class="wire-flow-item">
                  <span class="wire-flow-src">⛰️ Map 2 (Bump):</span>
                  <span class="wire-arrow">➔</span>
                  <span class="wire-flow-dst">Bitmap ➔ <strong>baseBumpTexmap</strong> (Cường độ: ${materialNumber(mat.params.bump, 0)})</span>
                </div>
                <div class="wire-flow-item highlight">
                  <span class="wire-flow-src">🌪️ Noise map → Map 3:</span>
                  <span class="wire-arrow">➔</span>
                  <select class="drawer-select inline" onchange="updateMatNoiseTarget(${idx}, this.value)">
                    <option value="refraction" ${noiseTarget === 'refraction' ? 'selected' : ''}>refractionTexmap (Refraction Amount)</option>
                    <option value="roughness" ${noiseTarget === 'roughness' ? 'selected' : ''}>baseRoughnessTexmap (Base Roughness)</option>
                    <option value="ior" ${noiseTarget === 'ior' ? 'selected' : ''}>baseIorTexmap (Base IOR)</option>
                    <option value="displacement" ${noiseTarget === 'displacement' ? 'selected' : ''}>displacementTexmap (Độ lồi lõm)</option>
                    <option value="opacity" ${noiseTarget === 'opacity' ? 'selected' : ''}>opacityTexmap (Độ trong suốt)</option>
                    <option value="none" ${noiseTarget === 'none' ? 'selected' : ''}>Tắt (Không cắm map)</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        </div>
      </td>
    `;
    tbody.appendChild(trDrawer);
  });

  if (selCountEl) selCountEl.textContent = selectedCount;
  updateExportSummaryBar();
}

function updateMatCoronaModel(idx, model) {
  const mat = studioMatState.materials[idx];
  if (!mat) return;
  const normalizedModel = model === "legacy" ? "legacy" : "physical";
  mat.params = mat.params || {};
  mat.params.corona_model = normalizedModel;
  scheduleMaterialDocumentSave(mat);
  const label = document.getElementById(`matCoronaModelLabel_${idx}`);
  if (label) label.textContent = normalizedModel === "legacy" ? "Corona Legacy" : "Corona Physical";
  if (idx === studioMatState.activeIdx) resetRealtimePass();
  showToast(`${mat.id}: cấu hình xuất ${normalizedModel === "legacy" ? "Corona Legacy" : "Corona Physical"}. Preview WebGL vẫn là PBR raster.`);
}

// Hàm mở / đóng Drawer thông số nâng cao
function toggleMaterialDrawer(idx, e) {
  if (e) e.stopPropagation();
  const drawer = document.getElementById(`matDrawer_${idx}`);
  const btn = document.getElementById(`btnExpand_${idx}`);
  if (!drawer) return;

  const isHidden = drawer.style.display === "none";
  drawer.style.display = isHidden ? "table-row" : "none";
  if (btn) {
    if (isHidden) {
      btn.classList.add("open");
      btn.textContent = "▲";
    } else {
      btn.classList.remove("open");
      btn.textContent = "▼";
    }
  }
}

// Cập nhật thông số nâng cao
function updateMatAdvParam(idx, key, val) {
  if (studioMatState.materials[idx]) {
    const params = studioMatState.materials[idx].params;
    const numericValue = Number(val);
    const clampedByKey = {
      level: [0, 1], bump: [0, 1], metalness: [0, 1], clearcoat: [0, 1],
      clearcoat_rough: [0, 1], translucency: [0, 1], refract_amount: [0, 1],
      opacity: [0, 1], ior: [1, 3], clearcoat_ior: [1, 3], texture_scale: [1, 3],
      anisotropy: [-1, 1], aniso_rot: [0, 360], dispersion: [10, 100]
    };
    const range = clampedByKey[key];
    const normalizedValue = typeof val === "boolean" ? val : (Number.isFinite(numericValue)
      ? (range ? Math.max(range[0], Math.min(range[1], numericValue)) : numericValue)
      : 0);
    params[key] = normalizedValue;
    scheduleMaterialDocumentSave(studioMatState.materials[idx]);
    if (idx === studioMatState.activeIdx && mat3dSceneState.sphereMaterial) {
      const material = mat3dSceneState.sphereMaterial;
      const numeric = Number(normalizedValue) || 0;
      const directProperties = {
        metalness: "metalness",
        clearcoat: "clearcoat",
        clearcoat_rough: "clearcoatRoughness",
        clearcoat_ior: "clearcoatIor",
        anisotropy: "anisotropy",
        refract_amount: "transmission",
        opacity: "opacity"
      };
      if (Object.prototype.hasOwnProperty.call(directProperties, key)) {
        const property = directProperties[key];
        if (property in material) material[property] = numeric;
        if (key === "opacity" && material.transparent !== undefined) {
          material.transparent = numeric < 1;
        }
        material.needsUpdate = true;
      }
      if (key === "bump") {
        const surface = resolveMaterialSurface(studioMatState.materials[idx]);
        material.bumpScale = numeric * surface.height_amount * materialBumpDistanceMeters(studioMatState.materials[idx].params);
        material.normalScale.set(numeric * surface.normal_strength, numeric * surface.normal_strength);
        material.needsUpdate = true;
      }
      if (key === "ior") {
        material.ior = Math.max(0, Math.min(3, numeric));
        const iorInput = document.getElementById(`matRow_${idx}`)?.querySelectorAll("input.mat-cell-num")[3];
        if (iorInput) iorInput.value = material.ior.toFixed(2);
        material.needsUpdate = true;
      }
      if (key === "translucency" || key === "clearcoat_ior") {
        showToast(`${key} được xuất theo Corona; raster preview WebGL chưa mô phỏng chính xác cổng này.`);
      }
      if (key === "refract_amount" && mat3dSceneState.currentNoiseMap &&
          studioMatState.materials[idx].params.noise_target === "refraction") {
        material.transmissionMap = mat3dSceneState.currentNoiseMap;
      }
      resetRealtimePass();
    }
  }
}

function applyNoiseTargetToPreview(target, params = {}) {
  const material = mat3dSceneState.sphereMaterial;
  const texture = mat3dSceneState.currentNoiseMap;
  if (!material) return;

  // Clear only slots owned by the Noise map; preserve the separately assigned Bump map.
  if (material.transmissionMap === texture) material.transmissionMap = null;
  if (material.roughnessMap === texture) material.roughnessMap = null;
  if (material.displacementMap === texture) material.displacementMap = null;
  if (material.alphaMap === texture) material.alphaMap = null;

  const destinations = {
    refraction: "transmissionMap",
    roughness: "roughnessMap",
    opacity: "alphaMap"
  };
  const property = destinations[target];
  if (texture && property && property in material) material[property] = texture;
  material.userData = material.userData || {};
  material.userData.previewUnsupportedMapTarget = target === "ior" && Boolean(texture) ? "ior" : null;
  if (target === "ior" && texture) {
    showToast("Map Noise → IOR được giữ cho export Corona; preview WebGL không hỗ trợ IOR thay đổi theo từng pixel.");
  }
  if (target === "displacement" && texture) {
    showToast("Map Noise → Displacement được giữ cho Cycles/Corona; preview realtime không chia lưới đủ dày để mô phỏng displacement thật.");
  }
  if (target === "refraction") material.transmission = Number(params.refract_amount ?? 0);
  if (target === "roughness") material.roughness = Number(params.roughness ?? 0.3);
  if (target === "opacity") {
    material.opacity = Number(params.opacity ?? 1);
    material.transparent = material.opacity < 1 || Boolean(texture);
  }

  material.needsUpdate = true;
  resetRealtimePass();
}

// Đổi cổng nối Map 3 cho 1 vật liệu cụ thể
function updateMatNoiseTarget(idx, target) {
  if (studioMatState.materials[idx]) {
    studioMatState.materials[idx].params.noise_target = target;
    scheduleMaterialDocumentSave(studioMatState.materials[idx]);
    if (idx === studioMatState.activeIdx) {
      applyNoiseTargetToPreview(target, studioMatState.materials[idx].params);
    }
    renderMaterialTable();
    showToast(`🔌 [${studioMatState.materials[idx].id}] Đã đổi cổng nối Map 3 sang: ${target}`);
  }
}

function handleGlobalNoiseTargetChange(target) {
  studioMatState.globalNoiseTarget = target;
  studioMatState.materials.forEach((mat, idx) => {
    mat.params.noise_target = target;
    scheduleMaterialDocumentSave(mat);
    if (idx === studioMatState.activeIdx) applyNoiseTargetToPreview(target, mat.params);
  });
  renderMaterialTable();
}

// Chỉnh sửa tên riêng từng dòng
function updateMatCustomName(idx, val) {
  if (studioMatState.materials[idx]) {
    studioMatState.materials[idx].custom_name = val.trim();
    scheduleMaterialDocumentSave(studioMatState.materials[idx]);
    if (idx === studioMatState.activeIdx) {
      const hudName = document.getElementById("hudMatName");
      if (hudName) hudName.textContent = val.trim();
    }
  }
}

// Chỉnh sửa 4 thông số chính (Level, Rough, Bump, IOR) với phản hồi 3D TỨC THÌ (Real-time Reactive)
function updateMatParamItem(idx, key, val) {
  if (!studioMatState.materials[idx]) return;
  const parsed = Number(val);
  const ranges = { level: [0, 1], roughness: [0, 1], bump: [0, 1], ior: [0, 3] };
  const range = ranges[key];
  const num = Number.isFinite(parsed) ? (range ? Math.max(range[0], Math.min(range[1], parsed)) : parsed) : 0;
  const activeMaterial = studioMatState.materials[idx];
  activeMaterial.params[key] = num;
  scheduleMaterialDocumentSave(activeMaterial);
  const inputIndex = { level: 0, roughness: 1, bump: 2, ior: 3 }[key];
  const row = document.getElementById(`matRow_${idx}`);
  const rowInput = row && inputIndex !== undefined ? row.querySelectorAll("input.mat-cell-num")[inputIndex] : null;
  if (rowInput) rowInput.value = num.toFixed(2);

  // Nếu dòng này đang được soi trên quả cầu 3D, cập nhật ngay lập tức giao diện 3D và thanh trượt
  if (idx === studioMatState.activeIdx && mat3dSceneState.sphereMaterial) {
    // 1. Level: Thay đổi độ sáng / độ đậm nhạt của Base Color (0 tới 1)
    if (key === "level") {
      const lvl = Math.max(0.0, Math.min(1.0, num));
      mat3dSceneState.sphereMaterial.color.setRGB(lvl, lvl, lvl);
      const hudLevel = document.getElementById("hudLevelVal");
      if (hudLevel) hudLevel.textContent = lvl.toFixed(2);
      const sLevel = document.getElementById("vpSliderLevel");
      const sLevelVal = document.getElementById("vpSliderLevelVal");
      if (sLevel) sLevel.value = lvl;
      if (sLevelVal) sLevelVal.textContent = lvl.toFixed(2);
    }

    // 2. Roughness (Rough): Độ bóng lộn hay nhám mờ (0.0 = bóng gương, 1.0 = nhám mờ)
    if (key === "roughness") {
      const rough = Math.max(0.0, Math.min(1.0, num));
      mat3dSceneState.sphereMaterial.roughness = rough;
      const hudR = document.getElementById("hudRoughnessVal");
      if (hudR) hudR.textContent = rough.toFixed(2);
      const sRough = document.getElementById("vpSliderRough");
      const sRoughVal = document.getElementById("vpSliderRoughVal");
      if (sRough) sRough.value = rough;
      if (sRoughVal) sRoughVal.textContent = rough.toFixed(2);
    }

    // 3. Bump: Cường độ rãnh vân gỗ nổi khối vi mô (0 tới 1)
    if (key === "bump") {
      const bScale = Math.max(0.0, Math.min(1.0, num));
      const surface = resolveMaterialSurface(studioMatState.materials[idx]);
      mat3dSceneState.sphereMaterial.bumpScale = bScale * surface.height_amount * materialBumpDistanceMeters(studioMatState.materials[idx]?.params || mat3dSceneState.params);
      mat3dSceneState.sphereMaterial.normalScale.set(bScale * surface.normal_strength, bScale * surface.normal_strength);
      const hudBump = document.getElementById("hudBumpVal");
      if (hudBump) hudBump.textContent = bScale.toFixed(2);
      const sBump = document.getElementById("vpSliderBump");
      const sBumpVal = document.getElementById("vpSliderBumpVal");
      if (sBump) sBump.value = bScale;
      if (sBumpVal) sBumpVal.textContent = bScale.toFixed(2);
    }

    // 4. IOR: chỉ số khúc xạ thực, cùng đơn vị Corona.
    if (key === "ior") {
      const actualIor = Math.max(0.0, Math.min(3.0, num));
      studioMatState.materials[idx].params.ior = actualIor;
      const row = document.getElementById(`matRow_${idx}`);
      const iorInput = row ? row.querySelectorAll("input.mat-cell-num")[3] : null;
      if (iorInput) iorInput.value = actualIor.toFixed(2);
      mat3dSceneState.sphereMaterial.ior = actualIor;
      const hudIor = document.getElementById("hudIorVal");
      if (hudIor) hudIor.textContent = actualIor.toFixed(2);
      const sIor = document.getElementById("vpSliderIor");
      const sIorVal = document.getElementById("vpSliderIorVal");
      if (sIor) sIor.value = actualIor;
      if (sIorVal) sIorVal.textContent = actualIor.toFixed(2);
      updateMaterialIorWarning(actualIor);
    }

    mat3dSceneState.sphereMaterial.needsUpdate = true;
    resetRealtimePass();
  }
}

function toggleMatRowSelected(idx, checked) {
  if (studioMatState.materials[idx]) {
    studioMatState.materials[idx].selected = checked;
    const selCountEl = document.getElementById("matSelectedCount");
    const selectedCount = studioMatState.materials.filter(m => m.selected).length;
    if (selCountEl) selCountEl.textContent = selectedCount;
    updateExportSummaryBar();
  }
}

function toggleSelectAllMaterials(checked) {
  studioMatState.materials.forEach(m => m.selected = checked);
  renderMaterialTable();
}

// Áp dụng thông số chung hàng loạt cho toàn bộ danh sách
function readMaterialNumberInput(id, fallback, minimum, maximum) {
  const input = document.getElementById(id);
  if (!input || String(input.value).trim() === "") return fallback;
  const value = Number(input.value);
  return Number.isFinite(value) ? Math.max(minimum, Math.min(maximum, value)) : fallback;
}

function applyGlobalParamsToAllMaterials() {
  const level = readMaterialNumberInput("globalMatLevel", 1.0, 0.0, 1.0);
  const rough = readMaterialNumberInput("globalMatRough", 0.30, 0.0, 1.0);
  const bump = readMaterialNumberInput("globalMatBump", 0.35, 0.0, 1.0);
  const ior = readMaterialNumberInput("globalMatIor", 1.52, 0.0, 3.0);

  studioMatState.materials.forEach(m => {
    m.params = m.params || {};
    m.params.level = level;
    m.params.roughness = rough;
    m.params.bump = bump;
    m.params.ior = ior;
    scheduleMaterialDocumentSave(m);
  });

  renderMaterialTable();
  if (studioMatState.activeIdx >= 0) {
    previewMaterialIn3D(studioMatState.activeIdx);
  }
  showToast("⚡ Đã đồng bộ thông số Level, Rough, Bump, IOR cho toàn bộ danh sách!");
}

// 3. Xem trước 1 vật liệu cụ thể trên quả cầu Three.js WebGL (Load 1024px cực mượt)
function previewMaterialIn3D(idx) {
  if (idx < 0 || idx >= studioMatState.materials.length) return;
  studioMatState.activeIdx = idx;
  const mat = studioMatState.materials[idx];
  mat.params = mat.params || {};
  mat.params.corona_model = mat.params.corona_model || "physical";
  const surface = resolveMaterialSurface(mat);
  const heightAsset = surface.maps.height.enabled ? surface.maps.height.asset : null;
  const normalAsset = surface.maps.normal.enabled ? surface.maps.normal.asset : null;
  const noiseAsset = surface.maps.noise.enabled ? surface.maps.noise.asset : null;
  const previousTextures = new Set([
    mat3dSceneState.currentTexture,
    mat3dSceneState.currentNormalMap,
    mat3dSceneState.currentBumpMap,
    mat3dSceneState.currentNoiseMap
  ].filter(Boolean));
  previousTextures.forEach(texture => texture.dispose());
  mat3dSceneState.currentTexture = null;
  mat3dSceneState.currentNormalMap = null;
  mat3dSceneState.currentBumpMap = null;
  mat3dSceneState.currentNoiseMap = null;
  const previewToken = ++mat3dSceneState.previewLoadToken;

  const physical = mat.params.corona_model === "physical";
  const modelLabel = document.getElementById(`matCoronaModelLabel_${idx}`);
  if (modelLabel) modelLabel.textContent = physical ? "Corona Physical" : "Corona Legacy";

  // Highlight dòng tương ứng
  document.querySelectorAll("#matTableBody tr").forEach(r => r.classList.remove("active-preview"));
  const row = document.getElementById(`matRow_${idx}`);
  if (row) row.classList.add("active-preview");

  // Highlight nút 3D
  document.querySelectorAll(".btn-row-3d").forEach(b => b.classList.remove("active"));
  const btn3d = document.getElementById(`btn3d_${idx}`);
  if (btn3d) btn3d.classList.add("active");

  const hudName = document.getElementById("hudMatName");
  if (hudName) hudName.textContent = mat.custom_name || mat.id || "Vật liệu gỗ";

  const readParam = (key, fallback) => {
    const value = Number(mat.params[key]);
    return Number.isFinite(value) ? value : fallback;
  };
  const lvlVal = Math.max(0.0, Math.min(1.0, readParam("level", 1.0)));
  const roughVal = Math.max(0.0, Math.min(1.0, readParam("roughness", 0.3)));
  const bumpVal = Math.max(0.0, Math.min(1.0, readParam("bump", 0.3)));
  const heightAmount = bumpVal * surface.height_amount;
  const normalStrength = bumpVal * surface.normal_strength;
  const iorVal = Math.max(0.0, Math.min(3.0, readParam("ior", 1.52)));
  const textureScale = Math.max(1.0, Math.min(3.0, readParam("texture_scale", 1.0)));
  mat3dSceneState.params.textureScale = textureScale;
  syncActiveMaterialSurfaceControls(mat);
  const textureScaleSelect = document.getElementById("selTextureScale");
  if (textureScaleSelect) textureScaleSelect.value = textureScale.toFixed(1);

  const hudLevel = document.getElementById("hudLevelVal");
  if (hudLevel) hudLevel.textContent = lvlVal.toFixed(2);

  const hudR = document.getElementById("hudRoughnessVal");
  if (hudR) hudR.textContent = roughVal.toFixed(2);

  const hudBump = document.getElementById("hudBumpVal");
  if (hudBump) hudBump.textContent = bumpVal.toFixed(2);

  const hudIor = document.getElementById("hudIorVal");
  if (hudIor) hudIor.textContent = iorVal.toFixed(2);

  // Đồng bộ giá trị lên các thanh điều khiển trong viewport.
  const sLevel = document.getElementById("vpSliderLevel");
  const sLevelVal = document.getElementById("vpSliderLevelVal");
  if (sLevel) sLevel.value = lvlVal;
  if (sLevelVal) sLevelVal.textContent = lvlVal.toFixed(2);

  const sRough = document.getElementById("vpSliderRough");
  const sRoughVal = document.getElementById("vpSliderRoughVal");
  if (sRough) sRough.value = roughVal;
  if (sRoughVal) sRoughVal.textContent = roughVal.toFixed(2);

  const sBump = document.getElementById("vpSliderBump");
  const sBumpVal = document.getElementById("vpSliderBumpVal");
  if (sBump) sBump.value = bumpVal;
  if (sBumpVal) sBumpVal.textContent = bumpVal.toFixed(2);

  const sIor = document.getElementById("vpSliderIor");
  const sIorVal = document.getElementById("vpSliderIorVal");
  if (sIor) sIor.value = iorVal;
  if (sIorVal) sIorVal.textContent = iorVal.toFixed(2);
  updateMaterialIorWarning(iorVal);

  // Giữ nguyên góc nhìn chính diện đẹp mắt của Shader Ball (không xoay lung tung)
  if (mat3dSceneState.activeModelGroup) {
    mat3dSceneState.activeModelGroup.rotation.y = 0.0;
  }

  // Đồng bộ thông số vào mat3dSceneState.params
  mat3dSceneState.params.level = lvlVal;
  mat3dSceneState.params.roughness = roughVal;
  mat3dSceneState.params.bumpAmount = bumpVal;
  mat3dSceneState.params.ior = iorVal;

  // Cập nhật Three.js Sphere Material chuẩn PBR Archviz
  if (mat3dSceneState.sphereMaterial) {
    mat3dSceneState.sphereMaterial.color.setRGB(lvlVal, lvlVal, lvlVal);
    mat3dSceneState.sphereMaterial.roughness = roughVal;
    mat3dSceneState.sphereMaterial.clearcoat = readParam("clearcoat", 0.0);
    mat3dSceneState.sphereMaterial.clearcoatRoughness = readParam("clearcoat_rough", 0.18);
    mat3dSceneState.sphereMaterial.ior = iorVal;
    mat3dSceneState.sphereMaterial.bumpScale = heightAmount * materialBumpDistanceMeters(mat.params);
    mat3dSceneState.sphereMaterial.normalScale.set(normalStrength, normalStrength);
    mat3dSceneState.sphereMaterial.transmission = readParam("refract_amount", 0);
    mat3dSceneState.sphereMaterial.metalness = readParam("metalness", 0);
    mat3dSceneState.sphereMaterial.opacity = readParam("opacity", 1);
    mat3dSceneState.sphereMaterial.transparent = mat3dSceneState.sphereMaterial.opacity < 1;
    mat3dSceneState.sphereMaterial.bumpMap = null;
    mat3dSceneState.sphereMaterial.normalMap = null;
    mat3dSceneState.sphereMaterial.clearcoatNormalMap = null;
    mat3dSceneState.sphereMaterial.map = null;
    mat3dSceneState.sphereMaterial.roughnessMap = null;
    mat3dSceneState.sphereMaterial.transmissionMap = null;
    mat3dSceneState.sphereMaterial.displacementMap = null;
    mat3dSceneState.sphereMaterial.alphaMap = null;
    mat3dSceneState.sphereMaterial.needsUpdate = true;
  }
  if (mat3dSceneState.studioTextureMaterial) {
    mat3dSceneState.studioTextureMaterial.map = null;
    mat3dSceneState.studioTextureMaterial.needsUpdate = true;
  }

  // Nạp Texture Base Color bằng preview-texture tối ưu (1024px)
  if (surface.maps.base_color.enabled && surface.maps.base_color.asset?.path) {
    const baseAsset = surface.maps.base_color.asset;
    const previewTexUrl = `/api/material/preview-texture?path=${encodeURIComponent(baseAsset.path)}`;
    loadMatTextureFromUrl(previewTexUrl, baseAsset.name, previewToken);
  }

  // Nạp chuyên sâu Map Bump / Normal thực tế nếu có trong thư mục
  const bumpPath = heightAsset?.path || null;
  const texLoader = new THREE.TextureLoader();
  const configureTexture = (tex, role) => {
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.colorSpace = THREE.NoColorSpace || tex.colorSpace;
    const maxAniso = mat3dSceneState.renderer?.capabilities?.getMaxAnisotropy?.() || 16;
    tex.anisotropy = Math.min(16, maxAniso);
    tex.generateMipmaps = true;
    tex.minFilter = THREE.LinearMipmapLinearFilter;
    tex.magFilter = THREE.LinearFilter;
    applyMaterialUvForRole(tex, mat, role, "material");
    return tex;
  };
  if (bumpPath) {
    texLoader.load(`/api/material/preview-texture?data_map=1&path=${encodeURIComponent(bumpPath)}`, (tex) => {
      if (previewToken !== mat3dSceneState.previewLoadToken) { tex.dispose(); return; }
      mat3dSceneState.currentBumpMap = configureTexture(tex, "height");
      const material = mat3dSceneState.sphereMaterial;
      material.bumpMap = tex;
      material.bumpScale = heightAmount * materialBumpDistanceMeters(mat.params);
      material.needsUpdate = true;
      resetRealtimePass();
    });
  } else {
    mat3dSceneState.currentBumpMap = null;
    mat3dSceneState.sphereMaterial.bumpMap = null;
  }
  if (normalAsset?.path) {
    texLoader.load(`/api/material/preview-texture?data_map=1&path=${encodeURIComponent(normalAsset.path)}`, (tex) => {
      if (previewToken !== mat3dSceneState.previewLoadToken) { tex.dispose(); return; }
      mat3dSceneState.currentNormalMap = configureTexture(tex, "normal");
      const material = mat3dSceneState.sphereMaterial;
      material.normalMap = tex;
      material.normalScale.set(normalStrength, normalStrength);
      material.clearcoatNormalMap = material.clearcoat > 0 ? tex : null;
      material.clearcoatNormalScale.set(normalStrength, normalStrength);
      material.needsUpdate = true;
      resetRealtimePass();
    });
  } else {
    mat3dSceneState.currentNormalMap = null;
    mat3dSceneState.sphereMaterial.normalMap = null;
    mat3dSceneState.sphereMaterial.clearcoatNormalMap = null;
  }
  if (noiseAsset?.path) {
    texLoader.load(`/api/material/preview-texture?data_map=1&path=${encodeURIComponent(noiseAsset.path)}`, (tex) => {
      if (previewToken !== mat3dSceneState.previewLoadToken) { tex.dispose(); return; }
      mat3dSceneState.currentNoiseMap = configureTexture(tex, "noise");
      applyNoiseTargetToPreview(mat.params.noise_target || "refraction", mat.params);
    });
  } else {
    mat3dSceneState.currentNoiseMap = null;
    applyNoiseTargetToPreview(mat.params.noise_target || "refraction", mat.params);
  }

  resetRealtimePass();
  showToast(`👁️ Đang soi 3D: ${mat.id} • ${mat.custom_name}`);
}

// Mở / Đóng panel thông số nâng cao hàng loạt
function toggleGlobalAdvPanel() {
  const panel = document.getElementById("panelGlobalAdvParams");
  const btn = document.getElementById("btnToggleGlobalAdv");
  if (!panel) return;
  const isHidden = panel.style.display === "none";
  panel.style.display = isHidden ? "flex" : "none";
  if (btn) {
    btn.innerHTML = isHidden ? "⚙️ Nâng Cao Hàng Loạt ▲" : "⚙️ Nâng Cao Hàng Loạt ▼";
  }
}

// Áp dụng thông số nâng cao hàng loạt cho tất cả vật liệu
function applyGlobalAdvParamsToAll() {
  const preset = document.getElementById("globPreset") ? document.getElementById("globPreset").value : "default";
  const metalness = readMaterialNumberInput("globMetalness", 0.0, 0.0, 1.0);
  const thinShell = document.getElementById("globThinShell") ? document.getElementById("globThinShell").checked : false;
  const aniso = readMaterialNumberInput("globAniso", 0.0, -1.0, 1.0);
  const anisoRot = readMaterialNumberInput("globAnisoRot", 0.0, 0.0, 360.0);
  const transl = readMaterialNumberInput("globTransl", 0.0, 0.0, 1.0);
  const refractAmount = readMaterialNumberInput("globRefractAmount", 0.0, 0.0, 1.0);
  const dispersion = readMaterialNumberInput("globDispersion", 40.0, 10.0, 100.0);
  const caustics = document.getElementById("globCaustics") ? document.getElementById("globCaustics").checked : false;
  const clearcoat = readMaterialNumberInput("globClearcoat", 0.0, 0.0, 1.0);
  const clearcoatRough = readMaterialNumberInput("globClearcoatRough", 0.2, 0.0, 1.0);
  const opacity = readMaterialNumberInput("globOpacity", 1.0, 0.0, 1.0);

  studioMatState.materials.forEach(m => {
    m.params = m.params || {};
    m.params.preset = preset;
    m.params.metalness = metalness;
    m.params.thin_shell = thinShell;
    m.params.anisotropy = aniso;
    m.params.aniso_rot = anisoRot;
    m.params.translucency = transl;
    m.params.refract_amount = refractAmount;
    m.params.dispersion = dispersion;
    m.params.caustics = caustics;
    m.params.clearcoat = clearcoat;
    m.params.clearcoat_rough = clearcoatRough;
    m.params.opacity = opacity;
    scheduleMaterialDocumentSave(m);
  });

  renderMaterialTable();
  if (studioMatState.activeIdx >= 0) {
    previewMaterialIn3D(studioMatState.activeIdx);
  }
  showToast("💾 Đã áp dụng toàn bộ thông số nâng cao cho tất cả vật liệu!");
  toggleGlobalAdvPanel();
}

// 7. Thay đổi các Checkbox Bộ Render Mục Tiêu
function handleTargetRendererChange() {
  const chkCorona = document.getElementById("chkTargetCorona");
  const chkVray = document.getElementById("chkTargetVrayMax");
  const chkSU = document.getElementById("chkTargetSketchup");
  const chkD5 = document.getElementById("chkTargetD5");

  studioMatState.targetRenderers.corona = chkCorona ? chkCorona.checked : true;
  studioMatState.targetRenderers.vray_3dsmax = chkVray ? chkVray.checked : false;
  studioMatState.targetRenderers.sketchup = chkSU ? chkSU.checked : false;
  studioMatState.targetRenderers.d5 = chkD5 ? chkD5.checked : false;

  // Toggle highlight class trên các thẻ label
  const updateLabelClass = (id, checked) => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("selected", checked);
  };
  updateLabelClass("lblChkCorona", studioMatState.targetRenderers.corona);
  updateLabelClass("lblChkVrayMax", studioMatState.targetRenderers.vray_3dsmax);
  updateLabelClass("lblChkSketchup", studioMatState.targetRenderers.sketchup);
  updateLabelClass("lblChkD5", studioMatState.targetRenderers.d5);

  // Tự động đổi tên hiển thị mặc định theo bộ render ưu tiên nếu chưa bị sửa tay
  let primaryTarget = "corona";
  if (studioMatState.targetRenderers.corona) primaryTarget = "corona";
  else if (studioMatState.targetRenderers.vray_3dsmax) primaryTarget = "vray_3dsmax";
  else if (studioMatState.targetRenderers.sketchup) primaryTarget = "sketchup";
  else if (studioMatState.targetRenderers.d5) primaryTarget = "d5";

  studioMatState.materials.forEach(m => {
    if (m.std_names && m.std_names[primaryTarget]) {
      m.custom_name = m.std_names[primaryTarget];
      scheduleMaterialDocumentSave(m);
    }
  });

  renderMaterialTable();
}

function updateExportSummaryBar() {
  const countEl = document.getElementById("exportCountText");
  const targetsEl = document.getElementById("exportTargetsText");
  if (!countEl || !targetsEl) return;

  const selCount = studioMatState.materials.filter(m => m.selected).length;
  countEl.textContent = `${selCount} vật liệu`;

  const targets = [];
  if (studioMatState.targetRenderers.corona) targets.push("Corona (3ds Max)");
  if (studioMatState.targetRenderers.vray_3dsmax) targets.push("V-Ray (3ds Max)");
  if (studioMatState.targetRenderers.sketchup) targets.push("SketchUp (V-Ray)");
  if (studioMatState.targetRenderers.d5) targets.push("D5 Render");

  targetsEl.textContent = targets.length > 0 ? targets.join(" • ") : "Chưa chọn bộ render nào";
}

// 8. Bắt đầu xuất toàn bộ thư viện vật liệu (1-Drag Script Master)
async function startMasterMaterialExportAction() {
  const selectedMats = studioMatState.materials.filter(m => m.selected);
  if (selectedMats.length === 0) {
    alert("Vui lòng chọn ít nhất 1 vật liệu để xuất!");
    return;
  }

  const anyTarget = Object.values(studioMatState.targetRenderers).some(v => v);
  if (!anyTarget) {
    alert("Vui lòng tích chọn ít nhất 1 bộ render mục tiêu (3ds Max Corona, V-Ray, SketchUp, hoặc D5)!");
    return;
  }

  const btn = document.getElementById("btnStartMasterExport");
  const outDirInput = document.getElementById("matCustomOutputDir");
  const customOut = outDirInput ? outDirInput.value.trim() : "";

  btn.disabled = true;
  btn.innerHTML = `<span class="spinner-core micro"></span> Đang xuất thư viện vật liệu...`;

  try {
    const payload = {
      materials: selectedMats,
      target_renderers: studioMatState.targetRenderers,
      custom_output_dir: customOut
    };

    const res = await fetch("/api/material/export-master-batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Không thể xuất thư viện vật liệu");
    }

    const data = await res.json();
    const conversionSummary = data.conversion_summary || {};
    showToast(`🎉 Đã xuất gói thư viện: ${data.package_name} • Trực tiếp ${conversionSummary.direct || 0}, bake ${conversionSummary.baked || 0}, gần đúng ${conversionSummary.approximate || 0}, chưa hỗ trợ ${conversionSummary.unsupported || 0}`);

    // Hiển thị nút tải file Master ZIP
    const zipBtn = document.getElementById("btnDownloadMasterZip");
    if (zipBtn && data.download_url) {
      zipBtn.href = data.download_url;
      zipBtn.style.display = "inline-flex";
    }

    const msg = `XUẤT THÀNH CÔNG THƯ VIỆN VẬT LIỆU!

` +
      `• Tổng số vật liệu: ${data.total_materials}
` +
      `• Thư mục đã lưu:
  ${data.package_dir}

` +
      `• Các scripts kéo thả đã tạo:
  ${data.scripts.join(", ")}

` +
      `Bạn có muốn mở ngay thư mục trên File Explorer không?`;

    if (confirm(msg)) {
      openOutputsFolder();
    }
  } catch (err) {
    console.error("Lỗi xuất master batch:", err);
    alert(`Lỗi xuất thư viện: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.innerHTML = `
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/></svg>
      XUẤT THƯ VIỆN VẬT LIỆU (1-DRAG SCRIPT CHO 3DS MAX / SKETCHUP / D5)
    `;
  }
}

// 9. Các hàm hỗ trợ nạp nhanh thư mục
function setMatFolderSampleRoot() {
  const input = document.getElementById("inputMatFolderScan");
  if (input) {
    input.value = serverRuntimePaths.base_dir ? `${serverRuntimePaths.base_dir}\\sample` : "sample";
    scanMaterialFolderAction(false);
  }
}

function setMatFolderSample21386() {
  const input = document.getElementById("inputMatFolderScan");
  if (input) {
    input.value = serverRuntimePaths.sample_dir ? `${serverRuntimePaths.base_dir}\\sample\\21386` : "sample\\21386";
    scanMaterialFolderAction(false);
  }
}

function setMatFolderSample21387() {
  const input = document.getElementById("inputMatFolderScan");
  if (input) {
    input.value = serverRuntimePaths.sample_dir ? `${serverRuntimePaths.base_dir}\\sample\\21387` : "sample\\21387";
    scanMaterialFolderAction(false);
  }
}

function setMatFolderSampleMelamine() {
  const input = document.getElementById("inputMatFolderScan");
  if (input) {
    input.value = serverRuntimePaths.sample_dir || (serverRuntimePaths.base_dir ? `${serverRuntimePaths.base_dir}\\sample\\MELAMINE S6` : "sample\\MELAMINE S6");
    scanMaterialFolderAction(false);
  }
}

function setMatFolderOutputs() {
  const input = document.getElementById("inputMatFolderScan");
  if (input) {
    input.value = activeOutputDir || serverRuntimePaths.outputs_dir || "outputs";
    scanMaterialFolderAction(false);
  }
}

async function handleBrowserFolderPick(e) {
  const input = document.getElementById("inputMatFolderScan");
  const files = Array.from(e?.target?.files || []);
  const supportedFiles = files.filter(file => window.MaterialFolderUpload?.isSupportedImageFile(file));
  if (supportedFiles.length === 0) {
    if (files.length > 0) alert("Không tìm thấy ảnh được hỗ trợ trong thư mục vừa chọn.");
    if (e?.target) e.target.value = "";
    return;
  }

  const totalMb = Math.max(1, Math.round(supportedFiles.reduce((sum, file) => sum + Number(file.size || 0), 0) / (1024 * 1024)));
  showToast(`📁 Đang nạp ${supportedFiles.length} ảnh (${totalMb} MB) từ thư mục bạn vừa chọn...`);
  try {
    if (materialPersistenceClient) await materialPersistenceClient.flushAll();
    const data = await window.MaterialFolderUpload.scanSelectedFiles(supportedFiles);
    await applyMaterialFolderScanResult(data, {
      input,
      sourceFolderName: data.upload_folder_name || "đã chọn",
    });
  } catch (err) {
    console.error("Lỗi tải thư mục vật liệu đã chọn:", err);
    alert(`Lỗi quét thư mục: ${err.message}`);
  } finally {
    if (e?.target) e.target.value = "";
  }
}

// Tự động quét mẫu sample khi người dùng chuyển sang tab Vật Liệu 3D
const origSwitchTab = window.switchTab;
window.switchTab = function(tabName) {
  if (typeof origSwitchTab === "function") origSwitchTab(tabName);
  if (tabName === "material-3d") {
    setTimeout(() => {
      onMatWindowResize();
      if (studioMatState.materials.length === 0) {
        const input = document.getElementById("inputMatFolderScan");
        if (input && !input.value.trim()) {
          input.value = serverRuntimePaths.base_dir ? `${serverRuntimePaths.base_dir}\\sample` : "sample";
        }
        scanMaterialFolderAction(true); // silent = true: không hiển thị popup alert nếu chưa quét được
      }
    }, 150);
  }
};

// ==============================================================================
// 10. TƯƠNG TÁC VIEWPORT 3D: THANH TRƯỢT 0-3, PHÓNG TO, FULL-RES & MODAL MAP
// ==============================================================================

// A. Quick sliders use 0-1 for Level/Rough/Bump and 0-3 for the material IOR.
function updateMaterialIorWarning(value) {
  const warning = document.getElementById("vpIorWarning");
  if (!warning) return;
  warning.hidden = Number(value) >= 1;
}

function handleViewportSliderChange(key, val) {
  const parsed = Number(val);
  const num = Number.isFinite(parsed)
    ? Math.max(0.0, Math.min(key === "ior" ? 3.0 : 1.0, parsed))
    : (key === "ior" ? 1.52 : 0.0);

  // Cập nhật số hiển thị cạnh slider
  if (key === "level") {
    const el = document.getElementById("vpSliderLevelVal");
    if (el) el.textContent = num.toFixed(2);
  } else if (key === "roughness") {
    const el = document.getElementById("vpSliderRoughVal");
    if (el) el.textContent = num.toFixed(2);
  } else if (key === "bump") {
    const el = document.getElementById("vpSliderBumpVal");
    if (el) el.textContent = num.toFixed(2);
  } else if (key === "ior") {
    const el = document.getElementById("vpSliderIorVal");
    if (el) el.textContent = num.toFixed(2);
    updateMaterialIorWarning(num);
  }

  const activeIdx = studioMatState.activeIdx;
  if (activeIdx >= 0 && studioMatState.materials[activeIdx]) {
    studioMatState.materials[activeIdx].params[key] = num;

    // Cập nhật giá trị vào ô input tương ứng trên bảng
    const row = document.getElementById(`matRow_${activeIdx}`);
    if (row) {
      const inputs = row.querySelectorAll("input.mat-cell-num");
      if (key === "level" && inputs[0]) inputs[0].value = num.toFixed(2);
      if (key === "roughness" && inputs[1]) inputs[1].value = num.toFixed(2);
      if (key === "bump" && inputs[2]) inputs[2].value = num.toFixed(2);
      if (key === "ior" && inputs[3]) inputs[3].value = num.toFixed(2);
    }

    // Cập nhật ngay Three.js Scene và HUD
    updateMatParamItem(activeIdx, key, num);
  } else if (mat3dSceneState.sphereMaterial) {
    if (key === "level") {
      mat3dSceneState.sphereMaterial.color.setRGB(num, num, num);
      const hudLevel = document.getElementById("hudLevelVal");
      if (hudLevel) hudLevel.textContent = num.toFixed(2);
    }
    if (key === "roughness") {
      mat3dSceneState.sphereMaterial.roughness = num;
      const hudR = document.getElementById("hudRoughnessVal");
      if (hudR) hudR.textContent = num.toFixed(2);
    }
    if (key === "bump") {
      const surface = resolveMaterialSurface(studioMatState.materials[activeIdx]);
      mat3dSceneState.sphereMaterial.bumpScale = num * surface.height_amount * materialBumpDistanceMeters(mat3dSceneState.params);
      mat3dSceneState.sphereMaterial.normalScale.set(num * surface.normal_strength, num * surface.normal_strength);
      const hudBump = document.getElementById("hudBumpVal");
      if (hudBump) hudBump.textContent = num.toFixed(2);
    }
    if (key === "ior") {
      mat3dSceneState.sphereMaterial.ior = num;
      const activeMaterial = studioMatState.materials[activeIdx];
      if (activeMaterial) activeMaterial.params.ior = num;
      const hudIor = document.getElementById("hudIorVal");
      if (hudIor) hudIor.textContent = num.toFixed(2);
    }
    mat3dSceneState.sphereMaterial.needsUpdate = true;
    resetRealtimePass();
  }
}

// B. Load ảnh gốc độ phân giải đầy đủ (Full-Resolution) vào quả cầu Three.js
function loadFullResTextureOnSphere() {
  if (studioMatState.activeIdx < 0 || !studioMatState.materials[studioMatState.activeIdx]) {
    showToast("⚠️ Vui lòng chọn 1 vật liệu từ danh sách để xem!");
    return;
  }
  const mat = studioMatState.materials[studioMatState.activeIdx];
  if (!mat.base_color || !mat.base_color.path) {
    showToast("⚠️ Vật liệu này không có ảnh màu gốc!");
    return;
  }
  showToast(`🖼️ Đang nạp ảnh gốc Full-Res: ${mat.base_color.name}...`);
  const fullUrl = `/api/material/full-image?path=${encodeURIComponent(mat.base_color.path)}`;
  const requestToken = mat3dSceneState.previewLoadToken;
  loadMatTextureFromUrl(fullUrl, `[Gốc Full-Res] ${mat.base_color.name}`, requestToken);
}

// C. Phóng to / Thu nhỏ Viewport 3D ra giữa màn hình
function toggleMaximizeViewport() {
  const panel = document.getElementById("mat3dViewportPanel");
  const btn = document.getElementById("btnMaximizeViewport");
  if (!panel) return;
  const isMax = panel.classList.toggle("maximized");
  if (btn) {
    btn.innerHTML = isMax ? "🗗" : "⛶";
    btn.title = isMax ? "Thu nhỏ khung 3D về kích thước ban đầu" : "Phóng to khung 3D ra toàn màn hình để soi chi tiết";
  }
  setTimeout(() => {
    onMatWindowResize();
  }, 120);
}

// D. Điều chỉnh tỉ lệ màn hình Three.js khi resize
function onMatWindowResize() {
  const container = document.getElementById("mat3dCanvasContainer");
  if (!container || !mat3dSceneState.renderer || !mat3dSceneState.camera) return;
  const width = container.clientWidth || 800;
  const height = container.clientHeight || 580;
  mat3dSceneState.camera.aspect = width / height;
  mat3dSceneState.camera.updateProjectionMatrix();
  mat3dSceneState.renderer.setSize(width, height);
}

window.addEventListener("resize", () => {
  if (document.getElementById("viewMaterial") && document.getElementById("viewMaterial").style.display !== "none") {
    onMatWindowResize();
  }
});

// E. Modal Chi Tiết Phóng To & Thay Thế Map
let currentMapModalIdx = -1;
let currentMapModalType = null;

function openMatMapModal(idx, mapType) {
  if (idx < 0 || idx >= studioMatState.materials.length) return;
  const mat = studioMatState.materials[idx];
  currentMapModalIdx = idx;
  currentMapModalType = mapType;

  const modal = document.getElementById("matMapModal");
  const badge = document.getElementById("lblMapModalType");
  const fnEl = document.getElementById("lblMapModalFileName");
  const matNameEl = document.getElementById("lblMapModalMatName");
  const pathEl = document.getElementById("lblMapModalPath");
  const imgEl = document.getElementById("imgMapModalLarge");
  const loader = document.getElementById("matMapModalLoading");

  if (!modal || !imgEl) return;

  let mapObj = null;
  let typeLabel = "MÀU GỐC";
  let badgeClass = "color";

  if (mapType === "base_color") {
    mapObj = mat.base_color;
    typeLabel = "MÀU GỐC (MAP 1)";
    badgeClass = "color";
  } else if (mapType === "bump") {
    mapObj = mat.bump;
    typeLabel = "MAP BUMP (MAP 2)";
    badgeClass = "bump";
  } else if (mapType === "normal") {
    mapObj = mat.normal;
    typeLabel = "NORMAL MAP TANGENT-SPACE";
    badgeClass = "bump";
  } else if (mapType === "noise") {
    mapObj = mat.noise;
    typeLabel = "MAP NOISE / REFRACT (MAP 3)";
    badgeClass = "noise";
  }

  if (badge) {
    badge.textContent = typeLabel;
    badge.className = `mat-map-badge ${badgeClass}`;
  }
  if (matNameEl) matNameEl.textContent = `Vật liệu: ${mat.id} (${mat.custom_name})`;

  if (mapObj && mapObj.path) {
    if (fnEl) fnEl.textContent = `${mapObj.name} (${mapObj.size_mb || 0} MB)`;
    if (pathEl) pathEl.textContent = mapObj.path;
    if (loader) loader.style.display = "flex";
    imgEl.onload = () => {
      if (loader) loader.style.display = "none";
    };
    imgEl.onerror = () => {
      if (loader) loader.style.display = "none";
    };
    imgEl.src = `/api/material/full-image?path=${encodeURIComponent(mapObj.path)}`;
  } else {
    if (fnEl) fnEl.textContent = "Chưa có file ảnh";
    if (pathEl) pathEl.textContent = "Vật liệu này chưa có map riêng";
    imgEl.src = "";
    if (loader) loader.style.display = "none";
  }

  modal.style.display = "flex";
}

function closeMatMapModal() {
  const modal = document.getElementById("matMapModal");
  if (modal) modal.style.display = "none";
  currentMapModalIdx = -1;
  currentMapModalType = null;
}

// Thay thế file ảnh nếu phần mềm nhận diện nhầm
async function handleReplaceMapFileSelected(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;

  if (currentMapModalIdx < 0 || !currentMapModalType) {
    showToast("⚠️ Không xác định được vật liệu cần đổi ảnh!");
    return;
  }

  const mat = studioMatState.materials[currentMapModalIdx];
  const loader = document.getElementById("matMapModalLoading");
  if (loader) loader.style.display = "flex";

  try {
    const formData = new FormData();
    formData.append("file", file);

    const res = await fetch("/api/material/upload-replacement", {
      method: "POST",
      body: formData
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Không thể tải file ảnh lên");
    }

    const data = await res.json();
    if (!data.success) {
      throw new Error(data.error || "Tải file thất bại");
    }

    // Cập nhật map cho vật liệu này
    mat[currentMapModalType] = {
      path: data.path,
      name: data.filename,
      size_mb: data.size_mb,
      map_kind: currentMapModalType === "normal" ? "normal" : currentMapModalType === "noise" ? "scalar" : "height"
    };
    scheduleMaterialDocumentSave(mat);

    // Cập nhật lại UI Modal
    const fnEl = document.getElementById("lblMapModalFileName");
    const pathEl = document.getElementById("lblMapModalPath");
    const imgEl = document.getElementById("imgMapModalLarge");

    if (fnEl) fnEl.textContent = `${data.filename} (${data.size_mb} MB)`;
    if (pathEl) pathEl.textContent = data.path;
    if (imgEl) imgEl.src = `/api/material/full-image?path=${encodeURIComponent(data.path)}`;

    // Re-render bảng danh sách để cập nhật thumbnail
    renderMaterialTable();

    // Nếu vật liệu này đang active soi 3D thì load lại luôn
    if (currentMapModalIdx === studioMatState.activeIdx) {
      previewMaterialIn3D(currentMapModalIdx);
    }

    showToast(`✅ Đã thay thế ảnh thành công: ${data.filename}`);
  } catch (err) {
    console.error("Lỗi thay thế ảnh:", err);
    alert(`Lỗi thay thế ảnh: ${err.message}`);
  } finally {
    if (loader) loader.style.display = "none";
    event.target.value = "";
  }
}
