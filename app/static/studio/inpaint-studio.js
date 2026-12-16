// Studio AI 4K — Offline Inpainting Studio (Big-LaMa + OpenCV)
(function () {
  "use strict";

  const state = {
    initialized: false,
    subMode: "single", // "single" | "batch"
    maskMode: "brush", // "brush" | "corner" | "combined"
    engine: "lama", // "lama" | "opencv"
    tool: "brush", // "brush" | "eraser"
    brushSize: 36,
    showMask: true,
    corner: "bottom-right",
    cornerShape: "rect",
    cornerW: 12,
    cornerH: 10,
    cornerMX: 0,
    cornerMY: 0,
    maskDilate: 8,
    featherPx: 6,
    outputFormat: "png",
    namingMode: "keep", // "keep" | "suffix"
    outputSuffix: "_clean",
    autoUpscale: false,

    // Single image data
    file: null,
    imageEl: null,
    imgWidth: 0,
    imgHeight: 0,
    isDrawing: false,
    lastPt: null,
    undoStack: [],
    hasBrushStrokes: false,
    lastResult: null,
    viewResultMode: "compare", // "compare" | "after"
    comparePct: 50,

    // Batch queue & interactive batch mask editor
    batchFiles: [],
    batchItems: [], // { file, relDir, relPath, status, stepEn, stepVi, result, error }
    batchPreviewIdx: 0,
    batchPreviewMeta: null,
    batchProgressState: null,
    batchStopRequested: false,
    batchTool: "box", // "box" | "brush" | "eraser"
    batchUseBox: true,
    batchBox: { left: 88, top: 90, width: 12, height: 10 }, // % coordinates (0..100)
    batchBoxCustom: false,
    batchIsDrawing: false,
    batchLastPt: null,
    batchUndoStack: [],
    batchHasBrushStrokes: false,
    batchImgWidth: 0,
    batchImgHeight: 0,
    modelInstalled: false,
    isBusy: false,
  };

  function $(id) {
    return document.getElementById(id);
  }

  function tr(en, vi) {
    return (typeof window.getAppLanguage === "function" && window.getAppLanguage() === "vi") ? vi : en;
  }

  function announce(msg) {
    const live = $("inpaintLiveStatus");
    if (live) live.textContent = msg;
  }

  function notify(msg, type) {
    announce(msg);
    if (typeof window.showAppToast === "function") {
      window.showAppToast(msg, type || "info");
    }
  }

  function syncRangeVisual(slider) {
    if (!slider) return;
    slider.style.setProperty("--attr-min", slider.min || "0");
    slider.style.setProperty("--attr-max", slider.max || "100");
    slider.style.setProperty("--control-value", slider.value);
  }

  function initToolbarKeyboardFallback(toolbarId) {
    if ("focusGroup" in HTMLElement.prototype) return;
    const bar = $(toolbarId);
    if (!bar) return;
    const getItems = () => Array.from(bar.querySelectorAll("button"));
    const items = getItems();
    items.forEach((b, i) => {
      b.tabIndex = i === 0 ? 0 : -1;
    });
    bar.addEventListener("focusin", ({ target }) => {
      const currentItems = getItems();
      if (currentItems.includes(target)) {
        currentItems.forEach((b) => {
          b.tabIndex = b === target ? 0 : -1;
        });
      }
    });
    bar.addEventListener("keydown", (e) => {
      const currentItems = getItems();
      const idx = currentItems.indexOf(document.activeElement);
      if (idx === -1) return;
      const rtl = getComputedStyle(bar).direction === "rtl";
      let next = null;
      if (e.key === "ArrowRight") next = (idx + (rtl ? -1 : 1) + currentItems.length) % currentItems.length;
      else if (e.key === "ArrowLeft") next = (idx + (rtl ? 1 : -1) + currentItems.length) % currentItems.length;
      else if (e.key === "Home") next = 0;
      else if (e.key === "End") next = currentItems.length - 1;
      if (next !== null) {
        e.preventDefault();
        currentItems[next].focus();
      }
    });
  }

  async function refreshInpaintStatus() {
    const badge = $("inpaintModelBadge");
    const dlBtn = $("btnDownloadLamaModel");
    const dlWrap = $("inpaintModelDownloadProgress");
    try {
      const res = await fetch("/api/inpaint/status");
      if (!res.ok) return;
      const data = await res.json();
      const installed = !!(data.model && data.model.installed);
      state.modelInstalled = installed;
      const hw = (data.hardware && (data.hardware.device === "directml" || data.hardware.device === "cuda"))
        ? (data.hardware.device_name || "GPU")
        : "CPU";
      const isVi = typeof window.getAppLanguage === "function" && window.getAppLanguage() === "vi";

      if (badge) {
        if (installed) {
          badge.className = "inpaint-model-badge ready";
          badge.textContent = isVi
            ? `✓ Big-LaMa ${data.model.actual_size_mb}MB • Sẵn sàng Offline (${hw})`
            : `✓ Big-LaMa ${data.model.actual_size_mb}MB • Ready Offline (${hw})`;
        } else {
          badge.className = "inpaint-model-badge missing";
          badge.textContent = isVi
            ? `⚠ Chưa có Big-LaMa (${data.model.expected_size_mb}MB) — Nhấn để tải`
            : `⚠ Big-LaMa missing (${data.model.expected_size_mb}MB) — Click to download`;
        }
      }
      if (dlBtn) dlBtn.style.display = installed ? "none" : "inline-flex";
      if (dlWrap && !(data.download && data.download.downloading)) {
        dlWrap.style.display = "none";
      }
    } catch (_) {
      // Ignore transient network errors while server starts
    }
  }

  async function downloadBigLamaModel() {
    const dlBtn = $("btnDownloadLamaModel");
    const dlWrap = $("inpaintModelDownloadProgress");
    const dlFill = $("inpaintModelDownloadFill");
    const dlText = $("inpaintModelDownloadText");
    if (dlBtn) dlBtn.disabled = true;
    if (dlWrap) dlWrap.style.display = "block";
    if (dlText) dlText.textContent = tr("Downloading Big-LaMa (~198MB)...", "Đang tải Big-LaMa (~198MB)...");

    const pollTimer = setInterval(async () => {
      try {
        const res = await fetch("/api/inpaint/status");
        if (!res.ok) return;
        const data = await res.json();
        if (data.download && data.download.downloading) {
          const pct = Math.max(5, Math.min(99, data.download.pct || 0));
          if (dlFill) dlFill.style.width = `${pct}%`;
          if (dlText) {
            dlText.textContent = tr(
              `Downloading Big-LaMa: ${data.download.downloaded_mb}/${data.download.total_mb} MB (${pct}%)`,
              `Đang tải Big-LaMa: ${data.download.downloaded_mb}/${data.download.total_mb} MB (${pct}%)`
            );
          }
        }
      } catch (_) {}
    }, 600);

    try {
      const res = await fetch("/api/inpaint/download-model", { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || tr("Model download failed", "Tải model thất bại"));
      if (dlFill) dlFill.style.width = "100%";
      if (dlText) dlText.textContent = tr("Big-LaMa downloaded! Ready offline.", "Đã tải xong Big-LaMa! Sẵn sàng chạy offline.");
      notify(tr("Big-LaMa offline model ready (~198MB)!", "Đã tải xong Big-LaMa offline (~198MB)!"), "success");
      await refreshInpaintStatus();
    } catch (err) {
      notify(tr(`Download error: ${err.message}`, `Lỗi tải Big-LaMa: ${err.message}`), "error");
    } finally {
      clearInterval(pollTimer);
      if (dlBtn) dlBtn.disabled = false;
    }
  }

  function updateSubModeUI() {
    const isBatch = state.subMode === "batch";
    const btnSingle = $("btnInpaintSubSingle");
    const btnBatch = $("btnInpaintSubBatch");
    if (btnSingle) {
      btnSingle.classList.toggle("active", !isBatch);
      btnSingle.setAttribute("aria-pressed", String(!isBatch));
    }
    if (btnBatch) {
      btnBatch.classList.toggle("active", isBatch);
      btnBatch.setAttribute("aria-pressed", String(isBatch));
    }

    const singleWs = $("inpaintSingleWorkspace");
    const batchWs = $("inpaintBatchWorkspace");
    if (singleWs) singleWs.style.display = isBatch ? "none" : "flex";
    if (batchWs) batchWs.style.display = isBatch ? "flex" : "none";

    const maskModeBlock = $("inpaintMaskModeBlock");
    if (maskModeBlock) maskModeBlock.style.display = isBatch ? "none" : "block";

    const stampBtn = $("btnStampCornerToMask");
    if (stampBtn) stampBtn.style.display = isBatch ? "none" : "inline-flex";

    const btnRunSingle = $("btnStartInpaint");
    const btnRunBatch = $("btnStartInpaintBatch");
    if (btnRunSingle) btnRunSingle.style.display = isBatch ? "none" : "flex";
    if (btnRunBatch) btnRunBatch.style.display = isBatch ? "flex" : "none";

    updateMaskModeUI();
    updateCornerPreviewBoxes();
    updateActionButtons();
  }

  function updateMaskModeUI() {
    const isBatch = state.subMode === "batch";
    document.querySelectorAll(".inpaint-mask-mode-btn").forEach((btn) => {
      const active = btn.getAttribute("data-mask-mode") === state.maskMode;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", String(active));
    });

    const brushGroup = $("inpaintBrushSettings");
    const cornerGroup = $("inpaintCornerSettings");
    if (brushGroup) {
      const showBrushInSingle = !isBatch && (state.maskMode === "brush" || state.maskMode === "combined");
      const showBrushInBatch = isBatch && (state.batchTool === "brush" || state.batchTool === "eraser");
      brushGroup.style.display = (showBrushInSingle || showBrushInBatch) ? "block" : "none";
    }
    if (cornerGroup) {
      cornerGroup.style.display = (isBatch || state.maskMode === "corner" || state.maskMode === "combined")
        ? "block"
        : "none";
    }

    const maskCanvas = $("inpaintMaskCanvas");
    if (maskCanvas) {
      const canPaint = state.maskMode === "brush" || state.maskMode === "combined";
      maskCanvas.style.pointerEvents = canPaint ? "auto" : "none";
      maskCanvas.style.cursor = canPaint ? "none" : "default";
    }
    updateBatchToolUI();
    updateCornerPreviewBoxes();
    updateActionButtons();
  }

  function computeCornerBoxPct() {
    const w = state.cornerW;
    const h = state.cornerH;
    const mx = state.cornerMX;
    const my = state.cornerMY;
    let left = 0;
    let top = 0;
    if (state.corner === "top-left") {
      left = mx;
      top = my;
    } else if (state.corner === "top-right") {
      left = Math.max(0, 100 - mx - w);
      top = my;
    } else if (state.corner === "bottom-left") {
      left = mx;
      top = Math.max(0, 100 - my - h);
    } else {
      left = Math.max(0, 100 - mx - w);
      top = Math.max(0, 100 - my - h);
    }
    return {
      left: Math.max(0, Math.min(100, left)),
      top: Math.max(0, Math.min(100, top)),
      width: Math.max(1, Math.min(100 - left, w)),
      height: Math.max(1, Math.min(100 - top, h)),
    };
  }

  function applyBoxStyle(boxEl, visible, customRect) {
    if (!boxEl) return;
    if (!visible) {
      boxEl.style.display = "none";
      return;
    }
    const rect = customRect || computeCornerBoxPct();
    boxEl.style.display = "flex";
    boxEl.style.left = `${rect.left}%`;
    boxEl.style.top = `${rect.top}%`;
    boxEl.style.width = `${rect.width}%`;
    boxEl.style.height = `${rect.height}%`;
    boxEl.style.borderRadius = state.cornerShape === "ellipse" ? "50%" : "6px";
  }

  function updateCornerPreviewBoxes() {
    const showSingleCorner = !!(
      state.imageEl &&
      (state.maskMode === "corner" || state.maskMode === "combined")
    );
    applyBoxStyle($("inpaintCornerPreviewBox"), showSingleCorner);
    const batchRect = state.batchBoxCustom ? state.batchBox : computeCornerBoxPct();
    if (!state.batchBoxCustom) {
      state.batchBox = { ...batchRect };
    }
    applyBoxStyle(
      $("inpaintBatchCornerPreviewBox"),
      state.batchFiles.length > 0 && state.batchUseBox,
      batchRect
    );
  }

  function updateActionButtons() {
    const btnRunSingle = $("btnStartInpaint");
    if (btnRunSingle) {
      const hasMask = state.maskMode === "corner"
        ? true
        : (state.maskMode === "combined" ? true : state.hasBrushStrokes);
      btnRunSingle.disabled = state.isBusy || !state.file || !hasMask;
    }
    const btnRunBatch = $("btnStartInpaintBatch");
    if (btnRunBatch) {
      const hasBatchSelection = state.batchUseBox || state.batchHasBrushStrokes;
      btnRunBatch.disabled = state.isBusy || state.batchFiles.length === 0 || !hasBatchSelection;
    }
  }

  function setCanvasTool(toolName) {
    state.tool = toolName;
    const btnBrush = $("btnInpaintToolBrush");
    const btnEraser = $("btnInpaintToolEraser");
    if (btnBrush) btnBrush.setAttribute("aria-pressed", String(toolName === "brush"));
    if (btnEraser) btnEraser.setAttribute("aria-pressed", String(toolName === "eraser"));
  }

  function toggleMaskVisibility() {
    state.showMask = !state.showMask;
    const btn = $("btnInpaintToggleMask");
    if (btn) btn.setAttribute("aria-pressed", String(state.showMask));
    const maskCanvas = $("inpaintMaskCanvas");
    if (maskCanvas) maskCanvas.style.opacity = state.showMask ? "0.58" : "0";
  }

  function pushUndoSnapshot() {
    const maskCanvas = $("inpaintMaskCanvas");
    if (!maskCanvas || !maskCanvas.width || !maskCanvas.height) return;
    const ctx = maskCanvas.getContext("2d", { willReadFrequently: true });
    state.undoStack.push(ctx.getImageData(0, 0, maskCanvas.width, maskCanvas.height));
    if (state.undoStack.length > 20) state.undoStack.shift();
  }

  function recomputeHasBrushStrokes() {
    const maskCanvas = $("inpaintMaskCanvas");
    if (!maskCanvas || !maskCanvas.width || !maskCanvas.height) {
      state.hasBrushStrokes = false;
      return;
    }
    const ctx = maskCanvas.getContext("2d", { willReadFrequently: true });
    const data = ctx.getImageData(0, 0, maskCanvas.width, maskCanvas.height).data;
    // Stride sample by 4 pixels for instant check on 4K masks, then verify precisely if needed
    let found = false;
    for (let i = 3; i < data.length; i += 16) {
      if (data[i] > 16) {
        found = true;
        break;
      }
    }
    if (!found) {
      for (let i = 3; i < data.length; i += 4) {
        if (data[i] > 16) {
          found = true;
          break;
        }
      }
    }
    state.hasBrushStrokes = found;
    updateActionButtons();
  }

  function undoMask() {
    const maskCanvas = $("inpaintMaskCanvas");
    if (!maskCanvas || state.undoStack.length === 0) {
      notify(tr("Nothing left to undo.", "Không còn bước nào để hoàn tác."), "info");
      return;
    }
    const ctx = maskCanvas.getContext("2d", { willReadFrequently: true });
    const prev = state.undoStack.pop();
    ctx.putImageData(prev, 0, 0);
    recomputeHasBrushStrokes();
    announce(tr("Undid latest brush stroke", "Đã hoàn tác nét tô gần nhất"));
  }

  function clearMask() {
    const maskCanvas = $("inpaintMaskCanvas");
    if (!maskCanvas || !maskCanvas.width || !maskCanvas.height) return;
    pushUndoSnapshot();
    const ctx = maskCanvas.getContext("2d", { willReadFrequently: true });
    ctx.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
    state.hasBrushStrokes = false;
    updateActionButtons();
    announce(tr("Cleared mask", "Đã xóa toàn bộ mặt nạ"));
  }

  function stampCornerPresetToMask() {
    const maskCanvas = $("inpaintMaskCanvas");
    if (!maskCanvas || !state.imgWidth || !state.imgHeight) {
      notify(tr("Load an image first before stamping the corner box.", "Hãy tải 1 ảnh lên trước khi áp khung góc."), "warning");
      return;
    }
    pushUndoSnapshot();
    const ctx = maskCanvas.getContext("2d");
    const box = computeCornerBoxPct();
    const x = (box.left / 100) * maskCanvas.width;
    const y = (box.top / 100) * maskCanvas.height;
    const w = (box.width / 100) * maskCanvas.width;
    const h = (box.height / 100) * maskCanvas.height;

    ctx.save();
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = "rgba(244, 63, 94, 1)";
    if (state.cornerShape === "ellipse") {
      ctx.beginPath();
      ctx.ellipse(x + w / 2, y + h / 2, w / 2, h / 2, 0, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.fillRect(x, y, w, h);
    }
    ctx.restore();

    state.hasBrushStrokes = true;
    if (state.maskMode === "corner") {
      state.maskMode = "brush";
      updateMaskModeUI();
    } else {
      updateActionButtons();
    }
    notify(
      tr("Corner box stamped onto brush mask — refine with Brush/Eraser!", "Đã áp khung góc vào mặt nạ cọ — bạn có thể dùng Cọ/Tẩy tinh chỉnh thêm!"),
      "success"
    );
  }

  function loadSingleInpaintFile(file) {
    if (!file) return;
    if (!file.type.startsWith("image/") && !/\.(png|jpe?g|webp|bmp|tiff?)$/i.test(file.name)) {
      notify(tr("Please select a valid image file (PNG, JPG, WEBP...).", "Vui lòng chọn tệp ảnh hợp lệ (PNG, JPG, WEBP...)."), "error");
      return;
    }

    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      state.file = file;
      state.imageEl = img;
      state.imgWidth = img.naturalWidth;
      state.imgHeight = img.naturalHeight;
      state.undoStack = [];
      state.hasBrushStrokes = false;
      state.lastResult = null;

      const imgCanvas = $("inpaintImageCanvas");
      const maskCanvas = $("inpaintMaskCanvas");
      imgCanvas.width = img.naturalWidth;
      imgCanvas.height = img.naturalHeight;
      maskCanvas.width = img.naturalWidth;
      maskCanvas.height = img.naturalHeight;

      const imgCtx = imgCanvas.getContext("2d");
      imgCtx.clearRect(0, 0, imgCanvas.width, imgCanvas.height);
      imgCtx.drawImage(img, 0, 0);

      const maskCtx = maskCanvas.getContext("2d");
      maskCtx.clearRect(0, 0, maskCanvas.width, maskCanvas.height);

      const metaLbl = $("inpaintImageMetaLabel");
      if (metaLbl) {
        metaLbl.textContent = `${file.name} • ${img.naturalWidth} × ${img.naturalHeight} px`;
      }

      $("inpaintDropZone").style.display = "none";
      $("inpaintResultWrap").style.display = "none";
      $("inpaintEditorWrap").style.display = "flex";

      updateCornerPreviewBoxes();
      updateActionButtons();
      URL.revokeObjectURL(url);
      announce(tr(`Loaded ${file.name} (${img.naturalWidth} × ${img.naturalHeight})`, `Đã nạp ảnh ${file.name} kích thước ${img.naturalWidth} x ${img.naturalHeight}`));
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      notify(tr("Unable to read this image file.", "Không thể đọc tệp ảnh này."), "error");
    };
    img.src = url;
  }

  function getCanvasPointerPos(e) {
    const maskCanvas = $("inpaintMaskCanvas");
    const rect = maskCanvas.getBoundingClientRect();
    const scaleX = maskCanvas.width / Math.max(1, rect.width);
    const scaleY = maskCanvas.height / Math.max(1, rect.height);
    return {
      x: (e.clientX - rect.left) * scaleX,
      y: (e.clientY - rect.top) * scaleY,
      displayX: e.clientX - rect.left,
      displayY: e.clientY - rect.top,
      scale: (scaleX + scaleY) * 0.5,
    };
  }

  function updateBrushCursorVisual(e) {
    const cursor = $("inpaintBrushCursor");
    const maskCanvas = $("inpaintMaskCanvas");
    if (!cursor || !maskCanvas) return;
    if (state.maskMode === "corner") {
      cursor.style.display = "none";
      return;
    }
    const rect = maskCanvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    if (x < 0 || y < 0 || x > rect.width || y > rect.height) {
      cursor.style.display = "none";
      return;
    }
    const size = Math.max(8, state.brushSize);
    cursor.style.display = "block";
    cursor.style.width = `${size}px`;
    cursor.style.height = `${size}px`;
    cursor.style.transform = `translate(${x - size / 2}px, ${y - size / 2}px)`;
    cursor.classList.toggle("eraser", state.tool === "eraser");
  }

  function drawStrokeSegment(fromPt, toPt, scale) {
    const maskCanvas = $("inpaintMaskCanvas");
    const ctx = maskCanvas.getContext("2d");
    const radiusPx = Math.max(2, (state.brushSize * scale) / 2);

    ctx.save();
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.lineWidth = radiusPx * 2;
    if (state.tool === "eraser") {
      ctx.globalCompositeOperation = "destination-out";
      ctx.strokeStyle = "rgba(0,0,0,1)";
      ctx.fillStyle = "rgba(0,0,0,1)";
    } else {
      ctx.globalCompositeOperation = "source-over";
      ctx.strokeStyle = "rgba(244, 63, 94, 1)";
      ctx.fillStyle = "rgba(244, 63, 94, 1)";
    }

    ctx.beginPath();
    ctx.moveTo(fromPt.x, fromPt.y);
    ctx.lineTo(toPt.x, toPt.y);
    ctx.stroke();

    // Fill end dot for single click taps
    ctx.beginPath();
    ctx.arc(toPt.x, toPt.y, radiusPx, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function initCanvasDrawing() {
    const maskCanvas = $("inpaintMaskCanvas");
    if (!maskCanvas) return;

    maskCanvas.addEventListener("pointerdown", (e) => {
      if (state.maskMode === "corner" || !state.file) return;
      if (e.button !== 0 && e.pointerType === "mouse") return;
      e.preventDefault();
      maskCanvas.setPointerCapture(e.pointerId);
      pushUndoSnapshot();
      state.isDrawing = true;
      const pt = getCanvasPointerPos(e);
      state.lastPt = pt;
      drawStrokeSegment(pt, pt, pt.scale);
      updateBrushCursorVisual(e);
    });

    maskCanvas.addEventListener("pointermove", (e) => {
      updateBrushCursorVisual(e);
      if (!state.isDrawing || !state.lastPt) return;
      e.preventDefault();
      const pt = getCanvasPointerPos(e);
      drawStrokeSegment(state.lastPt, pt, pt.scale);
      state.lastPt = pt;
    });

    const stopDrawing = (e) => {
      if (!state.isDrawing) return;
      state.isDrawing = false;
      state.lastPt = null;
      if (e && maskCanvas.hasPointerCapture && maskCanvas.hasPointerCapture(e.pointerId)) {
        maskCanvas.releasePointerCapture(e.pointerId);
      }
      recomputeHasBrushStrokes();
    };

    maskCanvas.addEventListener("pointerup", stopDrawing);
    maskCanvas.addEventListener("pointercancel", stopDrawing);
    maskCanvas.addEventListener("pointerleave", () => {
      const cursor = $("inpaintBrushCursor");
      if (cursor) cursor.style.display = "none";
    });
  }

  function exportBinaryMaskBlobFromCanvas(canvasId, hasStrokes) {
    return new Promise((resolve) => {
      const maskCanvas = $(canvasId);
      if (!maskCanvas || !maskCanvas.width || !maskCanvas.height || !hasStrokes) {
        resolve(null);
        return;
      }
      const out = document.createElement("canvas");
      out.width = maskCanvas.width;
      out.height = maskCanvas.height;
      const outCtx = out.getContext("2d");
      outCtx.fillStyle = "#000000";
      outCtx.fillRect(0, 0, out.width, out.height);
      const srcCtx = maskCanvas.getContext("2d", { willReadFrequently: true });
      const srcData = srcCtx.getImageData(0, 0, maskCanvas.width, maskCanvas.height);
      const dstImg = outCtx.createImageData(out.width, out.height);
      const s = srcData.data;
      const d = dstImg.data;
      for (let i = 0; i < s.length; i += 4) {
        const v = s[i + 3] > 16 ? 255 : 0;
        d[i] = v;
        d[i + 1] = v;
        d[i + 2] = v;
        d[i + 3] = 255;
      }
      outCtx.putImageData(dstImg, 0, 0);
      out.toBlob((blob) => resolve(blob), "image/png");
    });
  }

  function exportBinaryMaskBlob() {
    return exportBinaryMaskBlobFromCanvas("inpaintMaskCanvas", state.hasBrushStrokes);
  }

  async function runSingleInpaint() {
    if (!state.file || state.isBusy) return;
    if (state.maskMode === "brush" && !state.hasBrushStrokes) {
      notify(tr("Paint over the object or corner area to erase first.", "Hãy dùng cọ tô lên vùng dấu góc / vật thể cần xóa trước."), "warning");
      return;
    }

    state.isBusy = true;
    updateActionButtons();
    const loading = $("inpaintProcessingOverlay");
    const loadingText = $("inpaintProcessingText");
    if (loading) loading.style.display = "flex";
    if (loadingText) {
      loadingText.textContent = state.autoUpscale
        ? tr(
            "Erasing & reconstructing with Big-LaMa, then upscaling to 4K...",
            "Đang xóa & dựng lại vùng chọn bằng Big-LaMa, sau đó nâng cấp 4K..."
          )
        : (state.engine === "lama"
          ? tr("Big-LaMa AI is reconstructing the masked region...", "Big-LaMa AI đang dựng lại vùng ảnh...")
          : tr("OpenCV is reconstructing the masked region...", "OpenCV đang xử lý xóa vùng chọn..."));
    }

    try {
      const formData = new FormData();
      formData.append("file", state.file);
      formData.append("engine", state.engine);
      formData.append("mask_mode", state.maskMode);
      formData.append("corner", state.corner);
      formData.append("corner_width_pct", String(state.cornerW));
      formData.append("corner_height_pct", String(state.cornerH));
      formData.append("corner_margin_x_pct", String(state.cornerMX));
      formData.append("corner_margin_y_pct", String(state.cornerMY));
      formData.append("corner_shape", state.cornerShape);
      formData.append("mask_dilate", String(state.maskDilate));
      formData.append("feather_px", String(state.featherPx));
      formData.append("output_format", state.outputFormat);
      formData.append("naming_mode", state.namingMode);
      formData.append("output_suffix", state.outputSuffix || "_clean");
      formData.append("auto_upscale", state.autoUpscale ? "true" : "false");

      if (state.maskMode === "brush" || state.maskMode === "combined") {
        const maskBlob = await exportBinaryMaskBlob();
        if (maskBlob) {
          formData.append("mask_file", maskBlob, "mask.png");
        }
      }

      const res = await fetch("/api/inpaint", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || tr("Inpainting failed", "Xử lý xóa vùng thất bại"));

      state.lastResult = data;
      showSingleResult(data);
      const engineLabel = data.engine_used === "lama" ? "Big-LaMa AI" : "OpenCV";
      notify(
        tr(`Reconstructed with ${engineLabel} in ${data.elapsed_seconds}s!`, `Đã xóa & dựng lại thành công bằng ${engineLabel} trong ${data.elapsed_seconds}s!`),
        "success"
      );
    } catch (err) {
      notify(tr(`Error: ${err.message}`, `Lỗi: ${err.message}`), "error");
    } finally {
      state.isBusy = false;
      if (loading) loading.style.display = "none";
      updateActionButtons();
    }
  }

  function setComparePercent(pct) {
    const clamped = Math.max(0, Math.min(100, pct));
    state.comparePct = clamped;
    const afterWrap = $("inpaintAfterClip");
    const handle = $("inpaintCompareHandle");
    const range = $("inpaintCompareRange");
    if (afterWrap) afterWrap.style.clipPath = `inset(0 0 0 ${clamped}%)`;
    if (handle) handle.style.left = `${clamped}%`;
    if (range) {
      range.value = String(Math.round(clamped));
      range.setAttribute("aria-valuetext", `${Math.round(clamped)}% ảnh gốc`);
    }
  }

  function setResultViewMode(mode) {
    state.viewResultMode = mode;
    const btnCompare = $("btnInpaintViewCompare");
    const btnAfter = $("btnInpaintViewAfter");
    if (btnCompare) btnCompare.setAttribute("aria-pressed", String(mode === "compare"));
    if (btnAfter) btnAfter.setAttribute("aria-pressed", String(mode === "after"));

    const beforeImg = $("inpaintCompareBeforeImg");
    const afterClip = $("inpaintAfterClip");
    const handle = $("inpaintCompareHandle");
    const rangeWrap = $("inpaintCompareRangeWrap");
    if (mode === "after") {
      if (beforeImg) beforeImg.style.opacity = "0";
      if (afterClip) afterClip.style.clipPath = "inset(0 0 0 0)";
      if (handle) handle.style.display = "none";
      if (rangeWrap) rangeWrap.style.display = "none";
    } else {
      if (beforeImg) beforeImg.style.opacity = "1";
      if (handle) handle.style.display = "flex";
      if (rangeWrap) rangeWrap.style.display = "flex";
      setComparePercent(state.comparePct);
    }
  }

  function showSingleResult(data) {
    const bust = `?t=${Date.now()}`;
    $("inpaintCompareBeforeImg").src = `${data.original_url}${bust}`;
    $("inpaintCompareAfterImg").src = `${data.output_url}${bust}`;

    const dlLink = $("btnInpaintDownloadResult");
    if (dlLink) {
      dlLink.href = data.download_url;
      dlLink.setAttribute("download", data.output_filename);
    }

    const engineBadge = data.engine_used === "lama" ? "Big-LaMa AI" : tr("OpenCV (Fast)", "OpenCV (Không AI)");
    const maskLbl = tr("Erased", "Vùng xóa");
    $("inpaintResultStats").innerHTML = `
      <span class="inpaint-stat-chip accent">${engineBadge}${data.upscaled ? " + 4K" : ""}</span>
      <span class="inpaint-stat-chip">⏱ ${data.elapsed_seconds}s</span>
      <span class="inpaint-stat-chip">📐 ${data.resolution_label}</span>
      <span class="inpaint-stat-chip">💾 ${data.output_filesize_mb} MB</span>
      <span class="inpaint-stat-chip">🎯 ${maskLbl}: ${data.mask_coverage_pct}%</span>
    `;

    $("inpaintEditorWrap").style.display = "none";
    $("inpaintResultWrap").style.display = "flex";
    setComparePercent(50);
    setResultViewMode("compare");
  }

  function backToInpaintEditor() {
    $("inpaintResultWrap").style.display = "none";
    $("inpaintEditorWrap").style.display = "flex";
  }

  async function continueEditingResult() {
    if (!state.lastResult || !state.lastResult.output_url) return;
    try {
      const res = await fetch(state.lastResult.output_url);
      const blob = await res.blob();
      const nextFile = new File([blob], state.lastResult.output_filename || "cleaned.png", {
        type: blob.type || "image/png",
      });
      loadSingleInpaintFile(nextFile);
      notify(tr("Loaded cleaned image onto canvas to erase another area!", "Đã nạp ảnh vừa xóa lên khung vẽ để bạn xóa tiếp vùng khác!"), "info");
    } catch (err) {
      notify(tr(`Unable to load result: ${err.message}`, `Không thể nạp ảnh kết quả: ${err.message}`), "error");
    }
  }

  async function sendResultToUpscaler() {
    if (!state.lastResult || !state.lastResult.output_url) return;
    try {
      const res = await fetch(state.lastResult.output_url);
      const blob = await res.blob();
      const cleanFile = new File([blob], state.lastResult.output_filename || "cleaned.png", {
        type: blob.type || "image/png",
      });
      if (typeof window.loadImageFile === "function") {
        window.loadImageFile(cleanFile);
      }
      if (typeof window.switchTab === "function") {
        window.switchTab("single");
      }
      notify(tr("Sent cleaned image to AI Upscale!", "Đã chuyển ảnh sạch sang tab Nâng Cấp AI!"), "success");
    } catch (err) {
      notify(tr(`Unable to send to Upscaler: ${err.message}`, `Không thể chuyển ảnh sang Upscaler: ${err.message}`), "error");
    }
  }

  // ---- Batch interactive box-drag & brush-paint editor ----
  function updateBatchToolUI() {
    const btnBox = $("btnBatchToolBox");
    const btnBrush = $("btnBatchToolBrush");
    const btnEraser = $("btnBatchToolEraser");
    const btnToggleBox = $("btnBatchToggleBox");
    if (btnBox) btnBox.setAttribute("aria-pressed", String(state.batchTool === "box"));
    if (btnBrush) btnBrush.setAttribute("aria-pressed", String(state.batchTool === "brush"));
    if (btnEraser) btnEraser.setAttribute("aria-pressed", String(state.batchTool === "eraser"));
    if (btnToggleBox) btnToggleBox.setAttribute("aria-pressed", String(state.batchUseBox));

    const batchMaskCanvas = $("inpaintBatchMaskCanvas");
    const batchBoxEl = $("inpaintBatchCornerPreviewBox");
    const isBoxTool = state.batchTool === "box";
    if (batchMaskCanvas) {
      batchMaskCanvas.style.pointerEvents = "auto";
      batchMaskCanvas.style.cursor = isBoxTool ? "crosshair" : "none";
    }
    if (batchBoxEl) {
      batchBoxEl.style.pointerEvents = isBoxTool ? "auto" : "none";
    }
    const cursor = $("inpaintBatchBrushCursor");
    if (cursor && isBoxTool) {
      cursor.style.display = "none";
    }
  }

  function setInpaintBatchTool(tool) {
    state.batchTool = tool;
    if (tool === "brush" && !state.batchBoxCustom && !state.batchHasBrushStrokes) {
      // Automatically hide default corner box when user switches to Brush so only their strokes apply
      state.batchUseBox = false;
    } else if (tool === "box" && !state.batchUseBox) {
      state.batchUseBox = true;
    }
    updateMaskModeUI();
  }

  function toggleInpaintBatchBox() {
    state.batchUseBox = !state.batchUseBox;
    updateBatchToolUI();
    updateCornerPreviewBoxes();
    updateActionButtons();
    announce(state.batchUseBox ? tr("Batch selection box enabled", "Đã bật khung chọn hàng loạt") : tr("Batch selection box hidden", "Đã tắt khung chọn hàng loạt"));
  }

  function pushBatchUndoSnapshot() {
    const maskCanvas = $("inpaintBatchMaskCanvas");
    if (!maskCanvas || !maskCanvas.width || !maskCanvas.height) return;
    const ctx = maskCanvas.getContext("2d", { willReadFrequently: true });
    state.batchUndoStack.push(ctx.getImageData(0, 0, maskCanvas.width, maskCanvas.height));
    if (state.batchUndoStack.length > 20) state.batchUndoStack.shift();
  }

  function recomputeBatchBrushStrokes() {
    const maskCanvas = $("inpaintBatchMaskCanvas");
    if (!maskCanvas || !maskCanvas.width || !maskCanvas.height) {
      state.batchHasBrushStrokes = false;
      updateActionButtons();
      return;
    }
    const ctx = maskCanvas.getContext("2d", { willReadFrequently: true });
    const data = ctx.getImageData(0, 0, maskCanvas.width, maskCanvas.height).data;
    let found = false;
    for (let i = 3; i < data.length; i += 16) {
      if (data[i] > 16) { found = true; break; }
    }
    if (!found) {
      for (let i = 3; i < data.length; i += 4) {
        if (data[i] > 16) { found = true; break; }
      }
    }
    state.batchHasBrushStrokes = found;
    updateActionButtons();
  }

  function undoInpaintBatchMask() {
    const maskCanvas = $("inpaintBatchMaskCanvas");
    if (!maskCanvas || state.batchUndoStack.length === 0) {
      notify(tr("No brush strokes left to undo.", "Không còn bước cọ nào để hoàn tác."), "info");
      return;
    }
    const ctx = maskCanvas.getContext("2d", { willReadFrequently: true });
    ctx.putImageData(state.batchUndoStack.pop(), 0, 0);
    recomputeBatchBrushStrokes();
    announce(tr("Undid latest batch brush stroke", "Đã hoàn tác nét cọ hàng loạt"));
  }

  function clearInpaintBatchBrush() {
    const maskCanvas = $("inpaintBatchMaskCanvas");
    if (!maskCanvas || !maskCanvas.width || !maskCanvas.height) return;
    pushBatchUndoSnapshot();
    maskCanvas.getContext("2d").clearRect(0, 0, maskCanvas.width, maskCanvas.height);
    state.batchHasBrushStrokes = false;
    updateActionButtons();
    announce(tr("Cleared batch brush strokes", "Đã xóa toàn bộ nét cọ hàng loạt"));
  }

  function syncSlidersFromBatchBox() {
    const b = state.batchBox;
    const setSl = (id, lblId, val) => {
      const el = $(id);
      const lbl = $(lblId);
      const rounded = Math.round(val * 2) / 2;
      if (el) {
        const clamped = Math.max(parseFloat(el.min), Math.min(parseFloat(el.max), rounded));
        el.value = String(clamped);
        syncRangeVisual(el);
      }
      if (lbl) lbl.textContent = `${rounded}%`;
    };
    setSl("inpaintCornerW", "inpaintCornerWVal", b.width);
    setSl("inpaintCornerH", "inpaintCornerHVal", b.height);
    state.cornerW = Math.round(b.width * 2) / 2;
    state.cornerH = Math.round(b.height * 2) / 2;
  }

  function loadBatchPreviewAt(index, resetMask) {
    if (!state.batchItems.length) return;
    const idx = ((index % state.batchItems.length) + state.batchItems.length) % state.batchItems.length;
    state.batchPreviewIdx = idx;
    const item = state.batchItems[idx];
    const file = item.file;
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const imgCanvas = $("inpaintBatchImageCanvas");
      const maskCanvas = $("inpaintBatchMaskCanvas");
      // Cap batch editor canvas comfortably while preserving exact aspect ratio
      const maxDim = 1280;
      const scale = Math.min(1, maxDim / Math.max(img.naturalWidth, img.naturalHeight));
      const cw = Math.max(1, Math.round(img.naturalWidth * scale));
      const ch = Math.max(1, Math.round(img.naturalHeight * scale));

      // Preserve existing brush strokes scaled proportionally when switching preview image
      let prevMaskCopy = null;
      if (!resetMask && state.batchHasBrushStrokes && maskCanvas.width > 0 && maskCanvas.height > 0) {
        prevMaskCopy = document.createElement("canvas");
        prevMaskCopy.width = maskCanvas.width;
        prevMaskCopy.height = maskCanvas.height;
        prevMaskCopy.getContext("2d").drawImage(maskCanvas, 0, 0);
      }

      state.batchImgWidth = cw;
      state.batchImgHeight = ch;
      imgCanvas.width = cw;
      imgCanvas.height = ch;
      maskCanvas.width = cw;
      maskCanvas.height = ch;

      imgCanvas.getContext("2d").drawImage(img, 0, 0, cw, ch);
      const mCtx = maskCanvas.getContext("2d");
      mCtx.clearRect(0, 0, cw, ch);
      if (prevMaskCopy) {
        mCtx.drawImage(prevMaskCopy, 0, 0, cw, ch);
      } else if (resetMask) {
        state.batchUndoStack = [];
        state.batchHasBrushStrokes = false;
      }

      state.batchPreviewMeta = {
        idx,
        total: state.batchItems.length,
        name: item.relPath || file.name,
        w: img.naturalWidth,
        h: img.naturalHeight,
      };
      renderBatchPreviewCountLabel();
      const previewCard = $("inpaintBatchPreviewCard");
      if (previewCard) previewCard.style.display = "flex";
      const prevBtn = $("btnBatchPrevPreview");
      const nextBtn = $("btnBatchNextPreview");
      if (prevBtn) prevBtn.disabled = state.batchItems.length <= 1;
      if (nextBtn) nextBtn.disabled = state.batchItems.length <= 1;

      updateBatchToolUI();
      updateCornerPreviewBoxes();
      updateActionButtons();
      URL.revokeObjectURL(url);
    };
    img.onerror = () => URL.revokeObjectURL(url);
    img.src = url;
  }

  function renderBatchPreviewCountLabel() {
    const countLabel = $("inpaintBatchCountLabel");
    if (!countLabel || !state.batchPreviewMeta) return;
    const m = state.batchPreviewMeta;
    countLabel.textContent = tr(
      `Image ${m.idx + 1}/${m.total}: ${m.name} (${m.w}×${m.h})`,
      `Ảnh ${m.idx + 1}/${m.total}: ${m.name} (${m.w}×${m.h})`
    );
  }

  function initBatchInteractiveEditor() {
    const stage = $("inpaintBatchStage");
    const maskCanvas = $("inpaintBatchMaskCanvas");
    const boxEl = $("inpaintBatchCornerPreviewBox");
    if (!stage || !maskCanvas || !boxEl) return;

    let boxDrag = null; // { mode: 'draw'|'move'|'nw'|'ne'|'sw'|'se', startX, startY, origBox }

    const getStagePct = (clientX, clientY) => {
      const rect = stage.getBoundingClientRect();
      return {
        x: Math.max(0, Math.min(100, ((clientX - rect.left) / Math.max(1, rect.width)) * 100)),
        y: Math.max(0, Math.min(100, ((clientY - rect.top) / Math.max(1, rect.height)) * 100)),
      };
    };

    const getBatchCanvasPt = (e) => {
      const rect = maskCanvas.getBoundingClientRect();
      const scaleX = maskCanvas.width / Math.max(1, rect.width);
      const scaleY = maskCanvas.height / Math.max(1, rect.height);
      return {
        x: (e.clientX - rect.left) * scaleX,
        y: (e.clientY - rect.top) * scaleY,
        scale: (scaleX + scaleY) * 0.5,
      };
    };

    const updateBatchBrushCursor = (e) => {
      const cursor = $("inpaintBatchBrushCursor");
      if (!cursor) return;
      if (state.batchTool === "box") {
        cursor.style.display = "none";
        return;
      }
      const rect = maskCanvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      if (x < 0 || y < 0 || x > rect.width || y > rect.height) {
        cursor.style.display = "none";
        return;
      }
      const size = Math.max(8, state.brushSize);
      cursor.style.display = "block";
      cursor.style.width = `${size}px`;
      cursor.style.height = `${size}px`;
      cursor.style.transform = `translate(${x - size / 2}px, ${y - size / 2}px)`;
      cursor.classList.toggle("eraser", state.batchTool === "eraser");
    };

    const drawBatchStroke = (fromPt, toPt, scale) => {
      const ctx = maskCanvas.getContext("2d");
      const radiusPx = Math.max(2, (state.brushSize * scale) / 2);
      ctx.save();
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.lineWidth = radiusPx * 2;
      if (state.batchTool === "eraser") {
        ctx.globalCompositeOperation = "destination-out";
        ctx.strokeStyle = "rgba(0,0,0,1)";
        ctx.fillStyle = "rgba(0,0,0,1)";
      } else {
        ctx.globalCompositeOperation = "source-over";
        ctx.strokeStyle = "rgba(244, 63, 94, 1)";
        ctx.fillStyle = "rgba(244, 63, 94, 1)";
      }
      ctx.beginPath();
      ctx.moveTo(fromPt.x, fromPt.y);
      ctx.lineTo(toPt.x, toPt.y);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(toPt.x, toPt.y, radiusPx, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    };

    // Moving or resizing existing box via pointer on boxEl
    boxEl.addEventListener("pointerdown", (e) => {
      if (state.batchTool !== "box" || !state.batchFiles.length) return;
      if (e.button !== 0 && e.pointerType === "mouse") return;
      e.preventDefault();
      e.stopPropagation();
      const handle = e.target.getAttribute && e.target.getAttribute("data-handle");
      const pt = getStagePct(e.clientX, e.clientY);
      boxDrag = {
        mode: handle || "move",
        startX: pt.x,
        startY: pt.y,
        origBox: { ...state.batchBox },
      };
      boxEl.setPointerCapture(e.pointerId);
    });

    const handleBoxMove = (e) => {
      if (!boxDrag) return;
      e.preventDefault();
      const pt = getStagePct(e.clientX, e.clientY);
      const o = boxDrag.origBox;
      let { left, top, width, height } = o;

      if (boxDrag.mode === "draw") {
        const x0 = Math.min(boxDrag.startX, pt.x);
        const y0 = Math.min(boxDrag.startY, pt.y);
        const x1 = Math.max(boxDrag.startX, pt.x);
        const y1 = Math.max(boxDrag.startY, pt.y);
        left = x0;
        top = y0;
        width = Math.max(1.5, x1 - x0);
        height = Math.max(1.5, y1 - y0);
      } else if (boxDrag.mode === "move") {
        const dx = pt.x - boxDrag.startX;
        const dy = pt.y - boxDrag.startY;
        left = Math.max(0, Math.min(100 - width, o.left + dx));
        top = Math.max(0, Math.min(100 - height, o.top + dy));
      } else {
        const right = o.left + o.width;
        const bottom = o.top + o.height;
        if (boxDrag.mode.includes("w")) {
          left = Math.max(0, Math.min(right - 1.5, pt.x));
          width = right - left;
        }
        if (boxDrag.mode.includes("e")) {
          const newRight = Math.max(o.left + 1.5, Math.min(100, pt.x));
          width = newRight - o.left;
        }
        if (boxDrag.mode.includes("n")) {
          top = Math.max(0, Math.min(bottom - 1.5, pt.y));
          height = bottom - top;
        }
        if (boxDrag.mode.includes("s")) {
          const newBottom = Math.max(o.top + 1.5, Math.min(100, pt.y));
          height = newBottom - o.top;
        }
      }

      state.batchBox = { left, top, width, height };
      state.batchBoxCustom = true;
      state.batchUseBox = true;
      updateCornerPreviewBoxes();
      syncSlidersFromBatchBox();
      updateActionButtons();
    };

    const endBoxDrag = () => {
      if (!boxDrag) return;
      boxDrag = null;
      updateBatchToolUI();
    };

    boxEl.addEventListener("pointermove", handleBoxMove);
    boxEl.addEventListener("pointerup", endBoxDrag);
    boxEl.addEventListener("pointercancel", endBoxDrag);

    // Drawing new box OR painting brush strokes directly on maskCanvas
    maskCanvas.addEventListener("pointerdown", (e) => {
      if (!state.batchFiles.length) return;
      if (e.button !== 0 && e.pointerType === "mouse") return;
      e.preventDefault();
      maskCanvas.setPointerCapture(e.pointerId);

      if (state.batchTool === "box") {
        const pt = getStagePct(e.clientX, e.clientY);
        boxDrag = {
          mode: "draw",
          startX: pt.x,
          startY: pt.y,
          origBox: { left: pt.x, top: pt.y, width: 2, height: 2 },
        };
        state.batchBox = { left: pt.x, top: pt.y, width: 2, height: 2 };
        state.batchBoxCustom = true;
        state.batchUseBox = true;
        updateCornerPreviewBoxes();
        updateBatchToolUI();
      } else {
        pushBatchUndoSnapshot();
        state.batchIsDrawing = true;
        const pt = getBatchCanvasPt(e);
        state.batchLastPt = pt;
        drawBatchStroke(pt, pt, pt.scale);
        updateBatchBrushCursor(e);
      }
    });

    maskCanvas.addEventListener("pointermove", (e) => {
      if (state.batchTool === "box") {
        handleBoxMove(e);
        return;
      }
      updateBatchBrushCursor(e);
      if (!state.batchIsDrawing || !state.batchLastPt) return;
      e.preventDefault();
      const pt = getBatchCanvasPt(e);
      drawBatchStroke(state.batchLastPt, pt, pt.scale);
      state.batchLastPt = pt;
    });

    const stopBatchCanvas = (e) => {
      if (boxDrag) {
        endBoxDrag();
      }
      if (state.batchIsDrawing) {
        state.batchIsDrawing = false;
        state.batchLastPt = null;
        recomputeBatchBrushStrokes();
      }
      if (e && maskCanvas.hasPointerCapture && maskCanvas.hasPointerCapture(e.pointerId)) {
        maskCanvas.releasePointerCapture(e.pointerId);
      }
    };

    maskCanvas.addEventListener("pointerup", stopBatchCanvas);
    maskCanvas.addEventListener("pointercancel", stopBatchCanvas);
    maskCanvas.addEventListener("pointerleave", () => {
      const cursor = $("inpaintBatchBrushCursor");
      if (cursor) cursor.style.display = "none";
    });
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function handleBatchEntries(entries) {
    const valid = (entries || []).filter((it) => it && it.file);
    if (valid.length === 0) {
      notify(tr("No valid image files found.", "Không tìm thấy tệp ảnh hợp lệ."), "warning");
      return;
    }
    state.batchItems = valid.map((it) => ({
      file: it.file,
      relDir: it.relDir || "",
      relPath: it.relPath || it.file.name,
      status: "pending",
      stepEn: "",
      stepVi: "",
      result: null,
      error: null,
    }));
    state.batchFiles = state.batchItems.map((it) => it.file);
    state.batchPreviewIdx = 0;
    state.batchProgressState = null;
    renderBatchProgressBox();
    loadBatchPreviewAt(0, true);
    renderBatchQueueCards();

    const folderLbl = window.StudioBatchHelpers
      ? window.StudioBatchHelpers.summarizeFolderLabel(state.batchItems)
      : "";
    if (folderLbl) {
      notify(
        tr(
          `Loaded ${state.batchItems.length} images from "${folderLbl}" → outputs/${folderLbl}/`,
          `Đã nạp ${state.batchItems.length} ảnh từ "${folderLbl}" → outputs/${folderLbl}/`
        ),
        "info"
      );
    }
  }

  function handleBatchFiles(fileList) {
    const entries = window.StudioBatchHelpers
      ? window.StudioBatchHelpers.normalizeFileListEntries(fileList)
      : Array.from(fileList || [])
          .filter((f) => f.type.startsWith("image/") || /\.(png|jpe?g|webp|bmp|tiff?)$/i.test(f.name))
          .map((f) => ({ file: f, relDir: "", relPath: f.name }));
    handleBatchEntries(entries);
  }

  function renderBatchProgressBox() {
    const box = $("inpaintBatchProgressBox");
    const statusLegacy = $("inpaintBatchStatusBar");
    if (statusLegacy) statusLegacy.style.display = "none";
    if (!box) return;
    const p = state.batchProgressState;
    if (!p) {
      box.style.display = "none";
      return;
    }
    box.style.display = "flex";
    const titleEl = $("inpaintBatchProgressTitle");
    const countEl = $("inpaintBatchProgressCount");
    const barEl = $("inpaintBatchProgressBar");
    const stepEl = $("inpaintBatchProgressStep");
    const stopBtn = $("btnStopInpaintBatch");

    if (titleEl) titleEl.textContent = tr(p.titleEn, p.titleVi);
    if (countEl) {
      const pct = Math.max(0, Math.min(100, Math.round(p.pct || 0)));
      countEl.textContent = `${p.completed}/${p.total} (${pct}%)`;
    }
    if (barEl) {
      barEl.max = 100;
      barEl.value = Math.max(0, Math.min(100, Math.round(p.pct || 0)));
    }
    if (stepEl) stepEl.textContent = tr(p.stepEn, p.stepVi);
    if (stopBtn) {
      stopBtn.style.display = p.active ? "inline-flex" : "none";
      stopBtn.disabled = Boolean(state.batchStopRequested);
      stopBtn.textContent = state.batchStopRequested
        ? tr("Stopping...", "Đang dừng...")
        : tr("⏹ Stop", "⏹ Dừng");
    }
    box.classList.toggle("is-done", Boolean(p.finished && !p.hasError));
    box.classList.toggle("is-error", Boolean(p.hasError));
  }

  function renderBatchQueueCards() {
    const grid = $("inpaintBatchGrid");
    if (!grid) return;
    if (state.batchItems.length === 0) {
      grid.innerHTML = `<div class="empty-state">${tr("No images selected yet. Click above or drag & drop images / folder here.", "Chưa chọn ảnh nào. Nhấn nút bên trên hoặc kéo thả ảnh / thư mục vào đây.")}</div>`;
      return;
    }
    grid.innerHTML = "";
    const dlLabel = tr("⬇️ Download", "⬇️ Tải Về");
    const pendingLabel = tr("⏳ Ready to erase", "⏳ Sẵn sàng xóa vùng chọn");
    const stoppedLabel = tr("⏹ Stopped", "⏹ Đã dừng");

    state.batchItems.forEach((item) => {
      const card = document.createElement("div");
      card.className = `inpaint-batch-item status-${item.status}`;
      const displayRel = item.relDir ? `${item.relDir}/${item.file.name}` : item.file.name;
      const folderTag = item.relDir
        ? `<div class="batch-folder-chip" title="outputs/${escapeHtml(item.relDir)}">📁 ${escapeHtml(item.relDir)}</div>`
        : "";

      if (item.status === "error") {
        card.innerHTML = `
          ${folderTag}
          <div class="inpaint-batch-item-name" title="${escapeHtml(displayRel)}">${escapeHtml(item.file.name)}</div>
          <div class="inpaint-batch-item-status error">✕ ${escapeHtml(item.error)}</div>
        `;
      } else if (item.status === "done" && item.result) {
        const done = item.result;
        const outRel = done.output_rel_path || done.output_filename;
        card.innerHTML = `
          <img src="${done.output_url}?t=${Date.now()}" alt="${escapeHtml(done.output_filename)}" class="inpaint-batch-thumb" onclick="openLightbox('${done.output_url}')">
          ${folderTag}
          <div class="inpaint-batch-item-name" title="${escapeHtml(outRel)}">${escapeHtml(done.output_filename)}</div>
          <div class="inpaint-batch-item-meta">✓ ${done.elapsed_seconds}s • ${done.engine_used === "lama" ? "Big-LaMa" : "OpenCV"}${done.upscaled ? " + 4K" : ""}</div>
          <a class="btn-secondary inpaint-batch-dl" href="${done.download_url}" download="${escapeHtml(done.output_filename)}">${dlLabel}</a>
        `;
      } else if (item.status === "running") {
        const stepLabel = tr(item.stepEn || "Processing...", item.stepVi || "Đang xử lý...");
        card.innerHTML = `
          ${folderTag}
          <div class="inpaint-batch-item-name" title="${escapeHtml(displayRel)}">${escapeHtml(item.file.name)}</div>
          <div class="inpaint-batch-item-status running">⚙️ ${escapeHtml(stepLabel)}</div>
        `;
      } else if (item.status === "stopped") {
        card.innerHTML = `
          ${folderTag}
          <div class="inpaint-batch-item-name" title="${escapeHtml(displayRel)}">${escapeHtml(item.file.name)}</div>
          <div class="inpaint-batch-item-status pending">${stoppedLabel}</div>
        `;
      } else {
        card.innerHTML = `
          ${folderTag}
          <div class="inpaint-batch-item-name" title="${escapeHtml(displayRel)}">${escapeHtml(item.file.name)}</div>
          <div class="inpaint-batch-item-status pending">${pendingLabel}</div>
        `;
      }
      grid.appendChild(card);
    });
  }

  async function runBatchInpaint() {
    if (state.batchItems.length === 0 || state.isBusy) return;
    if (!state.batchUseBox && !state.batchHasBrushStrokes) {
      notify(tr("No mask selected. Drag a box or brush-paint on the sample image first.", "Chưa có vùng xóa nào. Hãy kéo khung hoặc bôi cọ lên ảnh mẫu trước."), "warning");
      return;
    }

    state.isBusy = true;
    state.batchStopRequested = false;
    updateActionButtons();

    const total = state.batchItems.length;
    const engLabel = state.engine === "lama" ? "Big-LaMa AI" : "OpenCV";
    const batchStart = performance.now();
    let processedCount = 0;
    let errorCount = 0;

    state.batchItems.forEach((it) => {
      it.status = "pending";
      it.stepEn = "";
      it.stepVi = "";
      it.result = null;
      it.error = null;
    });
    renderBatchQueueCards();

    let sharedMaskBlob = null;
    if (state.batchHasBrushStrokes) {
      sharedMaskBlob = await exportBinaryMaskBlobFromCanvas("inpaintBatchMaskCanvas", true);
    }

    const rect = state.batchUseBox
      ? (state.batchBoxCustom ? state.batchBox : computeCornerBoxPct())
      : null;

    const folderLbl = window.StudioBatchHelpers
      ? window.StudioBatchHelpers.summarizeFolderLabel(state.batchItems)
      : "";

    const setProgress = (patch) => {
      state.batchProgressState = Object.assign(
        {
          active: true,
          completed: processedCount,
          total,
          pct: 0,
          titleEn: `Smart Eraser (${engLabel}${state.autoUpscale ? " + 4K" : ""})`,
          titleVi: `Xóa Vật Thể AI (${engLabel}${state.autoUpscale ? " + 4K" : ""})`,
          stepEn: "",
          stepVi: "",
          finished: false,
          hasError: false,
        },
        state.batchProgressState || {},
        patch
      );
      renderBatchProgressBox();
    };

    try {
      for (let i = 0; i < total; i++) {
        if (state.batchStopRequested) {
          for (let j = i; j < total; j++) {
            state.batchItems[j].status = "stopped";
          }
          break;
        }

        const item = state.batchItems[i];
        const sessionId = `inp_${Date.now().toString(36)}_${i}_${Math.random().toString(36).slice(2, 6)}`;
        item.status = "running";
        item.stepEn = state.autoUpscale ? `Step 1/2: Erasing (${engLabel})...` : `Erasing (${engLabel})...`;
        item.stepVi = state.autoUpscale ? `Bước 1/2: Xóa vùng chọn (${engLabel})...` : `Đang xóa vùng chọn (${engLabel})...`;
        renderBatchQueueCards();

        const basePct = (i / total) * 100;
        const perItemSpan = 100 / total;
        setProgress({
          completed: i,
          pct: basePct + perItemSpan * 0.08,
          stepEn: `Image ${i + 1}/${total} (${item.file.name}) — ${item.stepEn}`,
          stepVi: `Ảnh ${i + 1}/${total} (${item.file.name}) — ${item.stepVi}`,
        });

        const pollTimer = setInterval(async () => {
          try {
            const pRes = await fetch(`/api/progress/${sessionId}`);
            if (!pRes.ok) return;
            const pData = await pRes.json();
            const itemFrac = Math.max(0, Math.min(1, (pData.pct || 0) / 100));
            let sEn = item.stepEn;
            let sVi = item.stepVi;
            if (pData.step === "inpainting") {
              sEn = state.autoUpscale ? `Step 1/2: Erasing (${engLabel})...` : `Erasing (${engLabel})...`;
              sVi = state.autoUpscale ? `Bước 1/2: Xóa vùng chọn (${engLabel})...` : `Đang xóa vùng chọn (${engLabel})...`;
            } else if (pData.step === "upscaling") {
              const tileTxt = pData.total > 1 ? ` (${pData.current}/${pData.total})` : "";
              sEn = `Step 2/2: Upscaling 4K${tileTxt}...`;
              sVi = `Bước 2/2: Nâng cấp 4K${tileTxt}...`;
            } else if (pData.step === "saving") {
              sEn = "Saving output file...";
              sVi = "Đang lưu tệp đầu ra...";
            }
            item.stepEn = sEn;
            item.stepVi = sVi;
            setProgress({
              completed: i,
              pct: basePct + perItemSpan * itemFrac,
              stepEn: `Image ${i + 1}/${total} (${item.file.name}) — ${sEn}`,
              stepVi: `Ảnh ${i + 1}/${total} (${item.file.name}) — ${sVi}`,
            });
          } catch (_) {}
        }, 400);

        try {
          const formData = new FormData();
          formData.append("file", item.file);
          formData.append("engine", state.engine);
          formData.append("mask_mode", "combined");
          formData.append("use_box", state.batchUseBox ? "true" : "false");
          if (state.batchUseBox && rect) {
            formData.append("box_x_pct", String(rect.left.toFixed(2)));
            formData.append("box_y_pct", String(rect.top.toFixed(2)));
            formData.append("box_w_pct", String(rect.width.toFixed(2)));
            formData.append("box_h_pct", String(rect.height.toFixed(2)));
          }
          formData.append("corner", state.corner);
          formData.append("corner_width_pct", String(state.cornerW));
          formData.append("corner_height_pct", String(state.cornerH));
          formData.append("corner_margin_x_pct", String(state.cornerMX));
          formData.append("corner_margin_y_pct", String(state.cornerMY));
          formData.append("corner_shape", state.cornerShape);
          formData.append("mask_dilate", String(state.maskDilate));
          formData.append("feather_px", String(state.featherPx));
          formData.append("output_format", state.outputFormat);
          formData.append("naming_mode", state.namingMode);
          formData.append("output_suffix", state.outputSuffix || "_clean");
          formData.append("rel_dir", item.relDir || "");
          formData.append("auto_upscale", state.autoUpscale ? "true" : "false");
          formData.append("client_session_id", sessionId);
          formData.append("save_input_preview", "false");

          if (sharedMaskBlob) {
            formData.append("mask_file", sharedMaskBlob, "batch_mask.png");
          }

          const res = await fetch("/api/inpaint", { method: "POST", body: formData });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || tr("Processing failed", "Xử lý thất bại"));

          item.status = "done";
          item.result = data;
          processedCount++;
        } catch (err) {
          item.status = "error";
          item.error = err.message || String(err);
          errorCount++;
        } finally {
          clearInterval(pollTimer);
        }

        renderBatchQueueCards();
        setProgress({
          completed: i + 1,
          pct: ((i + 1) / total) * 100,
        });
      }

      const elapsed = ((performance.now() - batchStart) / 1000).toFixed(1);
      const outDest = folderLbl ? `outputs/${folderLbl}/` : "outputs/";
      if (state.batchStopRequested) {
        setProgress({
          active: false,
          finished: true,
          hasError: errorCount > 0,
          completed: processedCount + errorCount,
          stepEn: `⏹ Stopped: ${processedCount}/${total} completed in ${elapsed}s (Errors: ${errorCount}) → ${outDest}`,
          stepVi: `⏹ Đã dừng: hoàn tất ${processedCount}/${total} ảnh trong ${elapsed}s (Lỗi: ${errorCount}) → ${outDest}`,
        });
        notify(
          tr(`Stopped batch after ${processedCount}/${total} images.`, `Đã dừng sau ${processedCount}/${total} ảnh.`),
          "warning"
        );
      } else {
        setProgress({
          active: false,
          finished: true,
          hasError: errorCount > 0,
          completed: total,
          pct: 100,
          stepEn: `✓ Completed ${processedCount}/${total} images in ${elapsed}s (Errors: ${errorCount}) → Saved to ${outDest}`,
          stepVi: `✓ Hoàn tất ${processedCount}/${total} ảnh trong ${elapsed}s (Lỗi: ${errorCount}) → Đã lưu tại ${outDest}`,
        });
        notify(
          tr(`Erased ${processedCount}/${total} images in ${elapsed}s!`, `Đã xóa xong ${processedCount}/${total} ảnh (${elapsed}s)!`),
          errorCount > 0 ? "warning" : "success"
        );
      }
    } catch (err) {
      setProgress({
        active: false,
        finished: true,
        hasError: true,
        stepEn: `✕ Error: ${err.message}`,
        stepVi: `✕ Lỗi: ${err.message}`,
      });
      notify(tr(`Batch error: ${err.message}`, `Lỗi xử lý hàng loạt: ${err.message}`), "error");
    } finally {
      state.isBusy = false;
      state.batchStopRequested = false;
      updateActionButtons();
      renderBatchProgressBox();
    }
  }

  function initCompareDrag() {
    const stage = $("inpaintCompareStage");
    if (!stage) return;
    let dragging = false;

    const updateFromClientX = (clientX) => {
      const rect = stage.getBoundingClientRect();
      const pct = ((clientX - rect.left) / Math.max(1, rect.width)) * 100;
      setComparePercent(pct);
    };

    stage.addEventListener("pointerdown", (e) => {
      if (state.viewResultMode !== "compare") return;
      dragging = true;
      stage.setPointerCapture(e.pointerId);
      updateFromClientX(e.clientX);
    });
    stage.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      updateFromClientX(e.clientX);
    });
    const endDrag = () => { dragging = false; };
    stage.addEventListener("pointerup", endDrag);
    stage.addEventListener("pointercancel", endDrag);

    const range = $("inpaintCompareRange");
    if (range) {
      range.addEventListener("input", () => {
        syncRangeVisual(range);
        setComparePercent(parseFloat(range.value));
      });
    }
  }

  function bindRange(id, labelId, suffix, onChange) {
    const el = $(id);
    const lbl = $(labelId);
    if (!el) return;
    const apply = () => {
      const val = parseFloat(el.value);
      syncRangeVisual(el);
      if (lbl) lbl.textContent = `${val}${suffix}`;
      el.setAttribute("aria-valuetext", `${val}${suffix}`);
      onChange(val);
    };
    el.addEventListener("input", apply);
    apply();
  }

  function initDropZone(zoneId, onFiles) {
    const zone = $(zoneId);
    if (!zone) return;
    ["dragenter", "dragover"].forEach((ev) => {
      zone.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        zone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      zone.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        zone.classList.remove("dragover");
      });
    });
    zone.addEventListener("drop", async (e) => {
      if (e.dataTransfer) {
        if (zoneId === "inpaintBatchDropZone" && window.StudioBatchHelpers) {
          const entries = await window.StudioBatchHelpers.extractDroppedImageEntries(e.dataTransfer);
          if (entries.length > 0) handleBatchEntries(entries);
          return;
        }
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          onFiles(e.dataTransfer.files);
        }
      }
    });
  }

  function initInpaintStudio() {
    if (state.initialized) return;
    if (!$("viewInpaint")) return;
    state.initialized = true;

    // Engine radios
    document.querySelectorAll("#inpaintEngineGroup .radio-card").forEach((card) => {
      card.addEventListener("click", () => {
        document.querySelectorAll("#inpaintEngineGroup .radio-card").forEach((c) => c.classList.remove("selected"));
        card.classList.add("selected");
        const radio = card.querySelector("input[type='radio']");
        if (radio) {
          radio.checked = true;
          state.engine = radio.value;
        }
      });
    });

    // Corner buttons (1-click snap box to corner)
    document.querySelectorAll(".inpaint-corner-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".inpaint-corner-btn").forEach((b) => {
          b.classList.remove("active");
          b.setAttribute("aria-pressed", "false");
        });
        btn.classList.add("active");
        btn.setAttribute("aria-pressed", "true");
        state.corner = btn.getAttribute("data-corner") || "bottom-right";
        state.batchBoxCustom = false;
        state.batchUseBox = true;
        updateBatchToolUI();
        updateCornerPreviewBoxes();
        updateActionButtons();
      });
    });

    // Corner shape select
    const shapeSel = $("inpaintCornerShape");
    if (shapeSel) {
      shapeSel.addEventListener("change", () => {
        state.cornerShape = shapeSel.value;
        updateCornerPreviewBoxes();
      });
    }

    const fmtSel = $("inpaintOutputFormat");
    if (fmtSel) {
      fmtSel.addEventListener("change", () => {
        state.outputFormat = fmtSel.value;
      });
    }

    const namingModeSel = $("inpaintNamingMode");
    const suffixRow = $("inpaintSuffixRow");
    const suffixInput = $("inpaintOutputSuffix");
    const syncInpaintNamingUI = () => {
      if (namingModeSel) state.namingMode = namingModeSel.value || "keep";
      if (suffixInput) state.outputSuffix = suffixInput.value || "_clean";
      if (suffixRow) suffixRow.style.display = state.namingMode === "suffix" ? "flex" : "none";
    };
    if (namingModeSel) namingModeSel.addEventListener("change", syncInpaintNamingUI);
    if (suffixInput) suffixInput.addEventListener("input", () => { state.outputSuffix = suffixInput.value; });
    syncInpaintNamingUI();

    const autoUpChk = $("inpaintAutoUpscale");
    if (autoUpChk) {
      autoUpChk.addEventListener("change", () => {
        state.autoUpscale = autoUpChk.checked;
      });
    }

    // Sliders
    bindRange("inpaintBrushSize", "inpaintBrushSizeVal", " px", (v) => { state.brushSize = v; });
    bindRange("inpaintCornerW", "inpaintCornerWVal", "%", (v) => { state.cornerW = v; state.batchBoxCustom = false; updateCornerPreviewBoxes(); });
    bindRange("inpaintCornerH", "inpaintCornerHVal", "%", (v) => { state.cornerH = v; state.batchBoxCustom = false; updateCornerPreviewBoxes(); });
    bindRange("inpaintCornerMX", "inpaintCornerMXVal", "%", (v) => { state.cornerMX = v; state.batchBoxCustom = false; updateCornerPreviewBoxes(); });
    bindRange("inpaintCornerMY", "inpaintCornerMYVal", "%", (v) => { state.cornerMY = v; state.batchBoxCustom = false; updateCornerPreviewBoxes(); });
    bindRange("inpaintMaskDilate", "inpaintMaskDilateVal", " px", (v) => { state.maskDilate = v; });
    bindRange("inpaintFeatherPx", "inpaintFeatherPxVal", " px", (v) => { state.featherPx = v; });

    // File inputs & Dropzones
    const singleInput = $("inpaintFileInput");
    if (singleInput) {
      singleInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files[0]) {
          loadSingleInpaintFile(e.target.files[0]);
          e.target.value = "";
        }
      });
    }
    const batchInput = $("inpaintBatchFileInput");
    if (batchInput) {
      batchInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files.length > 0) {
          handleBatchFiles(e.target.files);
          e.target.value = "";
        }
      });
    }
    const batchFolderInput = $("inpaintBatchFolderInput");
    if (batchFolderInput) {
      batchFolderInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files.length > 0) {
          handleBatchFiles(e.target.files);
          e.target.value = "";
        }
      });
    }

    initDropZone("inpaintDropZone", (files) => loadSingleInpaintFile(files[0]));
    initDropZone("inpaintBatchDropZone", (files) => handleBatchFiles(files));
    initCanvasDrawing();
    initBatchInteractiveEditor();
    initCompareDrag();
    initToolbarKeyboardFallback("inpaintCanvasToolbar");
    initToolbarKeyboardFallback("inpaintBatchToolbar");

    // Keyboard shortcuts when inpaint view is active
    document.addEventListener("keydown", (e) => {
      const view = $("viewInpaint");
      if (!view || view.style.display === "none") return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (state.subMode === "batch") undoInpaintBatchMask();
        else undoMask();
      } else if (e.key === "[") {
        const sl = $("inpaintBrushSize");
        if (sl) {
          sl.value = String(Math.max(6, state.brushSize - 6));
          sl.dispatchEvent(new Event("input"));
        }
      } else if (e.key === "]") {
        const sl = $("inpaintBrushSize");
        if (sl) {
          sl.value = String(Math.min(140, state.brushSize + 6));
          sl.dispatchEvent(new Event("input"));
        }
      }
    });

    // Clipboard paste support on Inpaint tab
    document.addEventListener("paste", (e) => {
      const view = $("viewInpaint");
      if (!view || view.style.display === "none" || state.subMode !== "single") return;
      const items = e.clipboardData && e.clipboardData.items;
      if (!items) return;
      for (let i = 0; i < items.length; i++) {
        if (items[i].type.startsWith("image/")) {
          const blob = items[i].getAsFile();
          if (blob) {
            const pasted = new File([blob], `clipboard_${Date.now()}.png`, { type: blob.type });
            loadSingleInpaintFile(pasted);
            notify(tr("Pasted image from clipboard!", "Đã dán ảnh từ clipboard!"), "info");
            break;
          }
        }
      }
    });

    updateSubModeUI();
    refreshInpaintStatus();
    window.addEventListener("renderprep:langchange", () => {
      refreshInpaintStatus();
      renderBatchPreviewCountLabel();
      renderBatchProgressBox();
      renderBatchQueueCards();
    });
  }

  // Expose handlers to HTML
  window.initInpaintStudio = initInpaintStudio;
  window.onInpaintTabActivated = () => {
    initInpaintStudio();
    refreshInpaintStatus();
  };
  window.switchInpaintSubMode = (mode) => {
    state.subMode = mode === "batch" ? "batch" : "single";
    updateSubModeUI();
  };
  window.setInpaintMaskMode = (mode) => {
    state.maskMode = mode;
    updateMaskModeUI();
  };
  window.setInpaintCanvasTool = setCanvasTool;
  window.toggleInpaintMaskVisibility = toggleMaskVisibility;
  window.undoInpaintMask = undoMask;
  window.clearInpaintMask = clearMask;
  window.stampCornerPresetToMask = stampCornerPresetToMask;
  window.downloadBigLamaModel = downloadBigLamaModel;
  window.runSingleInpaint = runSingleInpaint;
  window.runBatchInpaint = runBatchInpaint;
  window.stopInpaintBatch = () => {
    if (!state.isBusy) return;
    state.batchStopRequested = true;
    renderBatchProgressBox();
  };
  window.setInpaintResultViewMode = setResultViewMode;
  window.backToInpaintEditor = backToInpaintEditor;
  window.continueEditingInpaintResult = continueEditingResult;
  window.sendInpaintResultToUpscaler = sendResultToUpscaler;
  window.setInpaintBatchTool = setInpaintBatchTool;
  window.toggleInpaintBatchBox = toggleInpaintBatchBox;
  window.undoInpaintBatchMask = undoInpaintBatchMask;
  window.clearInpaintBatchBrush = clearInpaintBatchBrush;
  window.stepInpaintBatchPreview = (delta) => loadBatchPreviewAt(state.batchPreviewIdx + delta, false);
  window.clearInpaintBatchQueue = () => {
    if (state.isBusy) return;
    state.batchFiles = [];
    state.batchItems = [];
    state.batchPreviewIdx = 0;
    state.batchPreviewMeta = null;
    state.batchProgressState = null;
    state.batchUndoStack = [];
    state.batchHasBrushStrokes = false;
    state.batchBoxCustom = false;
    const card = $("inpaintBatchPreviewCard");
    if (card) card.style.display = "none";
    const statusBox = $("inpaintBatchStatusBar");
    if (statusBox) statusBox.style.display = "none";
    renderBatchProgressBox();
    renderBatchQueueCards();
    updateCornerPreviewBoxes();
    updateActionButtons();
  };
})();
