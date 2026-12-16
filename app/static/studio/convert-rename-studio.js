// RenderPrep AI Studio — Batch Convert Format & Rename Studio (100% Offline, Bilingual EN | VI)
(function () {
  "use strict";

  const state = {
    initialized: false,
    items: [], // { file, relDir, relPath, status, previewName, previewExt, previewCollided, result, error }
    targetFormat: "keep",
    quality: 95,
    webpLossless: false,
    bgColor: "#ffffff",
    keepIcc: true,
    stripExif: true,
    lowercaseExt: true,
    normalizeJpeg: true,

    namingMode: "keep", // "keep" | "suffix" | "sequence"
    suffix: "_clean",
    prefix: "",
    findText: "",
    replaceText: "",
    seqPattern: "Image",
    seqStart: 1,
    seqPad: 3,
    appendSeq: false,
    caseMode: "keep", // "keep" | "lower" | "upper" | "title"
    stripDiacritics: false,
    sortMode: "natural_asc",

    isBusy: false,
    stopRequested: false,
    progressState: null,
  };

  function $(id) {
    return document.getElementById(id);
  }

  function tr(en, vi) {
    return (typeof window.getAppLanguage === "function" && window.getAppLanguage() === "vi") ? vi : en;
  }

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatBytes(b) {
    if (window.StudioBatchHelpers && typeof window.StudioBatchHelpers.formatBytes === "function") {
      return window.StudioBatchHelpers.formatBytes(b);
    }
    const n = Number(b) || 0;
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  }

  function notify(msg, type) {
    if (typeof window.showAppToast === "function") {
      window.showAppToast(msg, type || "info");
    }
  }

  function removeVietnameseDiacritics(str) {
    return String(str || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D")
      .replace(/[^a-zA-Z0-9._-]+/g, "_")
      .replace(/_+/g, "_")
      .replace(/^_+|_+$/g, "");
  }

  function applyCaseMode(str, mode) {
    if (mode === "lower") return str.toLowerCase();
    if (mode === "upper") return str.toUpperCase();
    if (mode === "title") {
      return str.replace(/\b([a-zA-ZÀ-ỹ])([a-zA-ZÀ-ỹ]*)/g, (_, a, b) => a.toUpperCase() + b.toLowerCase());
    }
    return str;
  }

  function sanitizeStemClient(stem) {
    const cleaned = String(stem || "")
      .replace(/[<>:"/\\|?*\x00-\x1f]/g, "_")
      .replace(/^[\s.]+|[\s.]+$/g, "");
    return cleaned || "image";
  }

  function splitNameExt(filename) {
    const idx = filename.lastIndexOf(".");
    if (idx <= 0) return { stem: filename, ext: "png" };
    return { stem: filename.slice(0, idx), ext: filename.slice(idx + 1) };
  }

  function computeTargetExt(origExt) {
    let ext = state.targetFormat === "keep" ? (origExt || "png") : state.targetFormat;
    if (state.normalizeJpeg && ext.toLowerCase() === "jpeg") {
      ext = "jpg";
    }
    ext = state.lowercaseExt ? ext.toLowerCase() : ext.toUpperCase();
    if (!/^(png|jpg|jpeg|webp|bmp|tiff|tif)$/i.test(ext)) {
      ext = state.lowercaseExt ? "png" : "PNG";
    }
    return ext;
  }

  function sortItemsInPlace() {
    const m = state.sortMode;
    state.items.sort((a, b) => {
      if (m === "natural_desc") {
        return (b.relPath || b.file.name).localeCompare(a.relPath || a.file.name, undefined, { numeric: true, sensitivity: "base" });
      }
      if (m === "size_desc") {
        return (b.file.size || 0) - (a.file.size || 0);
      }
      if (m === "mtime_desc") {
        return (b.file.lastModified || 0) - (a.file.lastModified || 0);
      }
      return (a.relPath || a.file.name).localeCompare(b.relPath || b.file.name, undefined, { numeric: true, sensitivity: "base" });
    });
  }

  function recomputePreviews() {
    const seen = new Set();
    const startNum = Math.max(0, parseInt(state.seqStart, 10) || 1);
    const padLen = Math.max(1, Math.min(6, parseInt(state.seqPad, 10) || 3));

    state.items.forEach((item, idx) => {
      const { stem: origStem, ext: origExt } = splitNameExt(item.file.name);
      const seqStr = String(startNum + idx).padStart(padLen, "0");

      let base = origStem;
      if (state.namingMode === "sequence") {
        const pat = (state.seqPattern || "Image").trim() || "Image";
        base = `${pat}_${seqStr}`;
      } else {
        if (state.findText) {
          base = base.split(state.findText).join(state.replaceText || "");
        }
        if (state.prefix) {
          base = `${state.prefix}${base}`;
        }
        if (state.namingMode === "suffix" && state.suffix) {
          base = `${base}${state.suffix}`;
        }
        if (state.appendSeq) {
          base = `${base}_${seqStr}`;
        }
      }

      if (state.stripDiacritics) {
        base = removeVietnameseDiacritics(base);
      }
      base = applyCaseMode(base, state.caseMode);
      base = sanitizeStemClient(base);

      const outExt = computeTargetExt(origExt);
      const dirKey = (item.relDir || "").toLowerCase();

      // Mirror backend's automatic _1, _2 collision suffix in preview
      let finalStem = base;
      let collided = false;
      let counter = 1;
      while (seen.has(`${dirKey}/${finalStem.toLowerCase()}.${outExt.toLowerCase()}`)) {
        collided = true;
        finalStem = `${base}_${counter}`;
        counter++;
      }
      seen.add(`${dirKey}/${finalStem.toLowerCase()}.${outExt.toLowerCase()}`);

      item.previewStem = finalStem;
      item.previewExt = outExt;
      item.previewName = `${finalStem}.${outExt}`;
      item.previewCollided = collided;
    });
  }

  function updateControlVisibility() {
    const fmt = state.targetFormat;
    const isLossy = fmt === "jpg" || (fmt === "webp" && !state.webpLossless);
    const showWebpLossless = fmt === "webp";
    const showBgColor = fmt === "jpg" || fmt === "bmp";

    const qRow = $("crQualityRow");
    const wlRow = $("crWebpLosslessRow");
    const bgRow = $("crBgColorRow");
    if (qRow) qRow.style.display = isLossy ? "block" : "none";
    if (wlRow) wlRow.style.display = showWebpLossless ? "flex" : "none";
    if (bgRow) bgRow.style.display = showBgColor ? "flex" : "none";

    const mode = state.namingMode;
    const suffixRow = $("crSuffixRow");
    const seqBox = $("crSequenceBox");
    const origRulesBox = $("crOriginalRulesBox");
    if (suffixRow) suffixRow.style.display = mode === "suffix" ? "flex" : "none";
    if (seqBox) seqBox.style.display = mode === "sequence" ? "grid" : "none";
    if (origRulesBox) origRulesBox.style.display = mode === "sequence" ? "none" : "flex";
  }

  function updateActionButtons() {
    const btnRun = $("btnStartConvertRename");
    const btnZip = $("btnCrDownloadZip");
    const donePaths = state.items.filter((it) => it.status === "done" && it.result).map((it) => it.result.output_rel_path);
    if (btnRun) {
      btnRun.disabled = state.isBusy || state.items.length === 0;
    }
    if (btnZip) {
      btnZip.style.display = donePaths.length > 0 ? "inline-flex" : "none";
      btnZip.disabled = state.isBusy;
    }
  }

  function renderProgressBox() {
    const box = $("crProgressBox");
    if (!box) return;
    const p = state.progressState;
    if (!p) {
      box.style.display = "none";
      return;
    }
    box.style.display = "flex";
    const titleEl = $("crProgressTitle");
    const countEl = $("crProgressCount");
    const barEl = $("crProgressBar");
    const stepEl = $("crProgressStep");
    const stopBtn = $("btnStopConvertRename");

    const pct = Math.max(0, Math.min(100, Math.round(p.pct || 0)));
    if (titleEl) titleEl.textContent = tr(p.titleEn, p.titleVi);
    if (countEl) countEl.textContent = `${p.completed}/${p.total} (${pct}%)`;
    if (barEl) {
      barEl.max = 100;
      barEl.value = pct;
    }
    if (stepEl) stepEl.textContent = tr(p.stepEn, p.stepVi);
    if (stopBtn) {
      stopBtn.style.display = p.active ? "inline-flex" : "none";
      stopBtn.disabled = Boolean(state.stopRequested);
      stopBtn.textContent = state.stopRequested ? tr("Stopping...", "Đang dừng...") : tr("⏹ Stop", "⏹ Dừng");
    }
    box.classList.toggle("is-done", Boolean(p.finished && !p.hasError));
    box.classList.toggle("is-error", Boolean(p.hasError));
  }

  function renderSummaryBanner() {
    const bar = $("crSummaryBar");
    if (!bar) return;
    if (state.items.length === 0) {
      bar.style.display = "none";
      return;
    }
    bar.style.display = "flex";

    const totalIn = state.items.reduce((acc, it) => acc + (it.file.size || 0), 0);
    const doneItems = state.items.filter((it) => it.status === "done" && it.result);
    const folderLbl = window.StudioBatchHelpers
      ? window.StudioBatchHelpers.summarizeFolderLabel(state.items)
      : "";
    const outTarget = folderLbl ? `outputs/${folderLbl}/` : "outputs/";

    const countChip = $("crSummaryCount");
    const destChip = $("crSummaryDest");
    const sizeChip = $("crSummarySize");

    if (countChip) {
      countChip.textContent = tr(`${state.items.length} images`, `${state.items.length} ảnh`);
    }
    if (destChip) {
      destChip.textContent = `→ ${outTarget}`;
    }
    if (sizeChip) {
      if (doneItems.length > 0) {
        const doneIn = doneItems.reduce((acc, it) => acc + (it.result.input_bytes || 0), 0);
        const doneOut = doneItems.reduce((acc, it) => acc + (it.result.output_bytes || 0), 0);
        const delta = doneIn > 0 ? (((doneOut - doneIn) / doneIn) * 100).toFixed(1) : "0.0";
        const sign = Number(delta) > 0 ? "+" : "";
        sizeChip.textContent = `${formatBytes(doneIn)} → ${formatBytes(doneOut)} (${sign}${delta}%)`;
      } else {
        sizeChip.textContent = tr(`Total input: ${formatBytes(totalIn)}`, `Tổng gốc: ${formatBytes(totalIn)}`);
      }
    }
  }

  function renderPreviewTable() {
    recomputePreviews();
    renderSummaryBanner();
    updateActionButtons();

    const emptyEl = $("crEmptyState");
    const tableWrap = $("crTableWrapper");
    const tbody = $("crTableBody");
    if (!tbody) return;

    if (state.items.length === 0) {
      if (emptyEl) emptyEl.style.display = "flex";
      if (tableWrap) tableWrap.style.display = "none";
      tbody.innerHTML = "";
      return;
    }

    if (emptyEl) emptyEl.style.display = "none";
    if (tableWrap) tableWrap.style.display = "block";

    const rowsHtml = state.items.map((item, idx) => {
      const folderCell = item.relDir ? `<span class="batch-folder-chip">📁 ${esc(item.relDir)}</span>` : `<span class="cr-muted">—</span>`;
      const finalDisplayName = (item.status === "done" && item.result) ? item.result.output_filename : item.previewName;
      const collisionTag = (!item.result && item.previewCollided)
        ? ` <span class="cr-warn-tag" title="${esc(tr("Auto-numbered to avoid duplicate filename", "Tự động thêm _1 để tránh trùng tên"))}">_1</span>`
        : "";

      let sizeCell = `<span class="cr-muted">${formatBytes(item.file.size)}</span>`;
      if (item.status === "done" && item.result) {
        const d = item.result.size_delta_pct;
        const cls = d <= 0 ? "cr-size-down" : "cr-size-up";
        const sign = d > 0 ? "+" : "";
        sizeCell = `<span>${formatBytes(item.result.output_bytes)}</span> <span class="${cls}">(${sign}${d}%)</span>`;
      }

      let statusCell = `<span class="cr-status-pill pending">${esc(tr("Ready", "Sẵn sàng"))}</span>`;
      if (item.status === "running") {
        statusCell = `<span class="cr-status-pill running">⚙️ ${esc(tr("Converting...", "Đang xử lý..."))}</span>`;
      } else if (item.status === "done" && item.result) {
        statusCell = `<a class="cr-status-pill done" href="${item.result.download_url}" download="${esc(item.result.output_filename)}">✓ ${item.result.elapsed_seconds}s • ⬇️</a>`;
      } else if (item.status === "error") {
        statusCell = `<span class="cr-status-pill error" title="${esc(item.error)}">✕ ${esc(tr("Error", "Lỗi"))}</span>`;
      } else if (item.status === "stopped") {
        statusCell = `<span class="cr-status-pill pending">${esc(tr("Stopped", "Đã dừng"))}</span>`;
      }

      return `
        <tr class="cr-row status-${item.status}">
          <th scope="row" class="cr-col-idx">${idx + 1}</th>
          <td class="cr-col-folder">${folderCell}</td>
          <td class="cr-col-orig" title="${esc(item.relPath)}">${esc(item.file.name)}</td>
          <td class="cr-col-new" title="${esc(finalDisplayName)}"><strong>${esc(finalDisplayName)}</strong>${collisionTag}</td>
          <td class="cr-col-size">${sizeCell}</td>
          <td class="cr-col-status">${statusCell}</td>
        </tr>
      `;
    });

    tbody.innerHTML = rowsHtml.join("");
  }

  function loadEntries(entries) {
    const valid = (entries || []).filter((it) => it && it.file);
    if (valid.length === 0) {
      notify(tr("No valid image files found.", "Không tìm thấy tệp ảnh hợp lệ."), "warning");
      return;
    }
    state.items = valid.map((it) => ({
      file: it.file,
      relDir: it.relDir || "",
      relPath: it.relPath || it.file.name,
      status: "pending",
      previewStem: "",
      previewExt: "",
      previewName: "",
      previewCollided: false,
      result: null,
      error: null,
    }));
    sortItemsInPlace();
    state.progressState = null;
    renderProgressBox();
    renderPreviewTable();
  }

  function handleFileList(fileList) {
    const entries = window.StudioBatchHelpers
      ? window.StudioBatchHelpers.normalizeFileListEntries(fileList)
      : Array.from(fileList || []).map((f) => ({ file: f, relDir: "", relPath: f.name }));
    loadEntries(entries);
  }

  async function runConvertRenameBatch() {
    if (state.items.length === 0 || state.isBusy) return;
    state.isBusy = true;
    state.stopRequested = false;
    updateActionButtons();

    recomputePreviews();
    const total = state.items.length;
    const startMs = performance.now();
    let okCount = 0;
    let errCount = 0;

    state.items.forEach((it) => {
      it.status = "pending";
      it.result = null;
      it.error = null;
    });
    renderPreviewTable();

    const folderLbl = window.StudioBatchHelpers
      ? window.StudioBatchHelpers.summarizeFolderLabel(state.items)
      : "";

    const setProgress = (patch) => {
      state.progressState = Object.assign(
        {
          active: true,
          completed: okCount,
          total,
          pct: 0,
          titleEn: "Batch Convert & Rename",
          titleVi: "Đổi Đuôi & Đổi Tên Hàng Loạt",
          stepEn: "",
          stepVi: "",
          finished: false,
          hasError: false,
        },
        state.progressState || {},
        patch
      );
      renderProgressBox();
    };

    try {
      for (let i = 0; i < total; i++) {
        if (state.stopRequested) {
          for (let j = i; j < total; j++) state.items[j].status = "stopped";
          break;
        }
        const item = state.items[i];
        item.status = "running";
        renderPreviewTable();

        setProgress({
          completed: i,
          pct: ((i + 0.25) / total) * 100,
          stepEn: `Image ${i + 1}/${total}: ${item.file.name} → ${item.previewName}`,
          stepVi: `Ảnh ${i + 1}/${total}: ${item.file.name} → ${item.previewName}`,
        });

        try {
          const fd = new FormData();
          fd.append("file", item.file);
          fd.append("rel_dir", item.relDir || "");
          fd.append("target_format", state.targetFormat);
          fd.append("quality", String(state.quality));
          fd.append("webp_lossless", state.webpLossless ? "true" : "false");
          fd.append("bg_color", state.bgColor || "#ffffff");
          fd.append("keep_icc", state.keepIcc ? "true" : "false");
          fd.append("strip_exif", state.stripExif ? "true" : "false");
          fd.append("lowercase_ext", state.lowercaseExt ? "true" : "false");
          fd.append("normalize_jpeg", state.normalizeJpeg ? "true" : "false");
          fd.append("new_stem", item.previewStem || "");

          const res = await fetch("/api/convert-rename", { method: "POST", body: fd });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || tr("Conversion failed", "Chuyển đổi thất bại"));

          item.status = "done";
          item.result = data;
          okCount++;
        } catch (err) {
          item.status = "error";
          item.error = err.message || String(err);
          errCount++;
        }

        renderPreviewTable();
        setProgress({
          completed: i + 1,
          pct: ((i + 1) / total) * 100,
        });
      }

      const elapsed = ((performance.now() - startMs) / 1000).toFixed(1);
      const outDest = folderLbl ? `outputs/${folderLbl}/` : "outputs/";
      if (state.stopRequested) {
        setProgress({
          active: false,
          finished: true,
          hasError: errCount > 0,
          completed: okCount + errCount,
          stepEn: `⏹ Stopped: ${okCount}/${total} saved in ${elapsed}s (Errors: ${errCount}) → ${outDest}`,
          stepVi: `⏹ Đã dừng: lưu ${okCount}/${total} ảnh trong ${elapsed}s (Lỗi: ${errCount}) → ${outDest}`,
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
        notify(
          tr(`Converted & renamed ${okCount}/${total} images in ${elapsed}s!`, `Đã đổi đuôi & đổi tên ${okCount}/${total} ảnh (${elapsed}s)!`),
          errCount > 0 ? "warning" : "success"
        );
      }
    } finally {
      state.isBusy = false;
      state.stopRequested = false;
      updateActionButtons();
      renderProgressBox();
    }
  }

  async function downloadAllZip() {
    const paths = state.items
      .filter((it) => it.status === "done" && it.result && it.result.output_rel_path)
      .map((it) => it.result.output_rel_path);
    if (paths.length === 0) return;

    try {
      const res = await fetch("/api/crop-downsize/download-multi-zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ files: paths }),
      });
      if (!res.ok) throw new Error(tr("Unable to build ZIP", "Không thể tạo file ZIP"));
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `RenderPrep_ConvertRename_${paths.length}files.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      notify(err.message || String(err), "error");
    }
  }

  function clearQueue() {
    if (state.isBusy) return;
    state.items = [];
    state.progressState = null;
    renderProgressBox();
    renderPreviewTable();
  }

  function initConvertRenameStudio() {
    if (state.initialized) return;
    if (!$("viewConvertRename")) return;
    state.initialized = true;

    const bindVal = (id, prop, eventName = "input", transform = (v) => v, onAfter = null) => {
      const el = $(id);
      if (!el) return;
      const sync = () => {
        state[prop] = transform(el.type === "checkbox" ? el.checked : el.value);
        if (onAfter) onAfter();
        updateControlVisibility();
        renderPreviewTable();
      };
      el.addEventListener(eventName, sync);
      sync();
    };

    bindVal("crTargetFormat", "targetFormat", "change");
    bindVal("crQuality", "quality", "input", (v) => parseInt(v, 10) || 95, () => {
      const lbl = $("crQualityVal");
      if (lbl) lbl.textContent = `${state.quality}%`;
    });
    bindVal("crWebpLossless", "webpLossless", "change");
    bindVal("crBgColor", "bgColor", "input");
    bindVal("crKeepIcc", "keepIcc", "change");
    bindVal("crStripExif", "stripExif", "change");
    bindVal("crLowercaseExt", "lowercaseExt", "change");
    bindVal("crNormalizeJpeg", "normalizeJpeg", "change");

    bindVal("crNamingMode", "namingMode", "change");
    bindVal("crSuffix", "suffix", "input");
    bindVal("crPrefix", "prefix", "input");
    bindVal("crFind", "findText", "input");
    bindVal("crReplace", "replaceText", "input");
    bindVal("crSeqPattern", "seqPattern", "input");
    bindVal("crSeqStart", "seqStart", "input", (v) => parseInt(v, 10) || 1);
    bindVal("crSeqPad", "seqPad", "change", (v) => parseInt(v, 10) || 3);
    bindVal("crAppendSeq", "appendSeq", "change");
    bindVal("crCaseMode", "caseMode", "change");
    bindVal("crStripDiacritics", "stripDiacritics", "change");
    bindVal("crSortMode", "sortMode", "change", (v) => v, () => sortItemsInPlace());

    const fileInput = $("crFileInput");
    if (fileInput) {
      fileInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files.length > 0) {
          handleFileList(e.target.files);
          e.target.value = "";
        }
      });
    }
    const folderInput = $("crFolderInput");
    if (folderInput) {
      folderInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files.length > 0) {
          handleFileList(e.target.files);
          e.target.value = "";
        }
      });
    }

    const dropZone = $("crDropZone");
    if (dropZone) {
      ["dragenter", "dragover"].forEach((ev) => {
        dropZone.addEventListener(ev, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dropZone.classList.add("dragover");
        });
      });
      ["dragleave", "drop"].forEach((ev) => {
        dropZone.addEventListener(ev, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dropZone.classList.remove("dragover");
        });
      });
      dropZone.addEventListener("drop", async (e) => {
        if (!e.dataTransfer) return;
        if (window.StudioBatchHelpers) {
          const entries = await window.StudioBatchHelpers.extractDroppedImageEntries(e.dataTransfer);
          if (entries.length > 0) loadEntries(entries);
        } else if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          handleFileList(e.dataTransfer.files);
        }
      });
    }

    window.addEventListener("renderprep:langchange", () => {
      renderProgressBox();
      renderPreviewTable();
    });

    updateControlVisibility();
    renderPreviewTable();
  }

  window.initConvertRenameStudio = initConvertRenameStudio;
  window.onConvertRenameTabActivated = () => {
    initConvertRenameStudio();
    renderPreviewTable();
  };
  window.runConvertRenameBatch = runConvertRenameBatch;
  window.stopConvertRenameBatch = () => {
    if (!state.isBusy) return;
    state.stopRequested = true;
    renderProgressBox();
  };
  window.clearConvertRenameQueue = clearQueue;
  window.downloadConvertRenameZip = downloadAllZip;
})();
