// RenderPrep AI Studio — Shared Batch Folder Drop, Naming & Unified Progress Helpers
(function () {
  "use strict";

  const IMAGE_EXT_RE = /\.(png|jpe?g|webp|bmp|tiff?)$/i;

  function isSupportedImageFile(file) {
    if (!file || !file.name) return false;
    if (file.type && file.type.startsWith("image/")) return true;
    return IMAGE_EXT_RE.test(file.name);
  }

  function extractDirFromRelPath(relPath) {
    if (!relPath) return "";
    const norm = String(relPath).replace(/\\/g, "/").replace(/^\/+/, "");
    const parts = norm.split("/").filter(Boolean);
    if (parts.length <= 1) return "";
    return parts.slice(0, -1).join("/");
  }

  function naturalSortEntries(entries) {
    return entries.sort((a, b) => {
      const pa = (a.relPath || a.file.name || "");
      const pb = (b.relPath || b.file.name || "");
      return pa.localeCompare(pb, undefined, { numeric: true, sensitivity: "base" });
    });
  }

  function normalizeFileListEntries(fileList) {
    const out = [];
    Array.from(fileList || []).forEach((file) => {
      if (!isSupportedImageFile(file)) return;
      const relPath = file.webkitRelativePath ? file.webkitRelativePath.replace(/\\/g, "/") : file.name;
      const relDir = extractDirFromRelPath(relPath);
      out.push({ file, relDir, relPath });
    });
    return naturalSortEntries(out);
  }

  function readAllDirectoryEntries(dirReader) {
    return new Promise((resolve) => {
      const results = [];
      const readNext = () => {
        dirReader.readEntries(
          (batch) => {
            if (!batch || batch.length === 0) {
              resolve(results);
            } else {
              results.push(...batch);
              readNext();
            }
          },
          () => resolve(results)
        );
      };
      readNext();
    });
  }

  async function walkEntry(entry, parentRelDir, out) {
    if (!entry) return;
    if (entry.isFile) {
      await new Promise((resolve) => {
        entry.file(
          (file) => {
            if (isSupportedImageFile(file)) {
              const relDir = parentRelDir || "";
              const relPath = relDir ? `${relDir}/${file.name}` : file.name;
              out.push({ file, relDir, relPath });
            }
            resolve();
          },
          () => resolve()
        );
      });
    } else if (entry.isDirectory) {
      const nextDir = parentRelDir ? `${parentRelDir}/${entry.name}` : entry.name;
      const reader = entry.createReader();
      const children = await readAllDirectoryEntries(reader);
      for (const child of children) {
        await walkEntry(child, nextDir, out);
      }
    }
  }

  async function extractDroppedImageEntries(dataTransfer) {
    if (!dataTransfer) return [];
    const items = dataTransfer.items;
    if (items && items.length > 0 && typeof items[0].webkitGetAsEntry === "function") {
      const rootEntries = [];
      for (let i = 0; i < items.length; i++) {
        const entry = items[i].webkitGetAsEntry();
        if (entry) rootEntries.push(entry);
      }
      if (rootEntries.length > 0) {
        const collected = [];
        for (const entry of rootEntries) {
          await walkEntry(entry, "", collected);
        }
        return naturalSortEntries(collected);
      }
    }
    return normalizeFileListEntries(dataTransfer.files);
  }

  function summarizeFolderLabel(entries) {
    if (!entries || entries.length === 0) return "";
    const topFolders = new Set();
    entries.forEach((item) => {
      if (item.relDir) {
        topFolders.add(item.relDir.split("/")[0]);
      }
    });
    if (topFolders.size === 1) {
      return Array.from(topFolders)[0];
    }
    if (topFolders.size > 1) {
      return `${topFolders.size} folders`;
    }
    return "";
  }

  function formatBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  }

  window.StudioBatchHelpers = {
    isSupportedImageFile,
    extractDirFromRelPath,
    normalizeFileListEntries,
    extractDroppedImageEntries,
    summarizeFolderLabel,
    formatBytes,
  };
})();
