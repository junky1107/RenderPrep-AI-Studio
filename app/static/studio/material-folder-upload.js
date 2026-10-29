(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.MaterialFolderUpload = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const IMAGE_EXTENSIONS = new Set([".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"]);
  const MAX_FILES = 256;
  const MAX_TOTAL_BYTES = 1024 * 1024 * 1024;
  const MAX_FILE_BYTES = 512 * 1024 * 1024;

  function isSupportedImageFile(file) {
    const name = String(file?.name || "");
    const dot = name.lastIndexOf(".");
    return dot >= 0 && IMAGE_EXTENSIONS.has(name.slice(dot).toLowerCase());
  }

  function relativePathFor(file) {
    return String(file?.webkitRelativePath || "").replace(/\\/g, "/");
  }

  async function scanSelectedFiles(fileList, dependencies = {}) {
    const files = Array.from(fileList || []).filter(isSupportedImageFile);
    if (!files.length) throw new Error("Thư mục bạn chọn không có ảnh được hỗ trợ.");
    if (files.length > MAX_FILES) throw new Error(`Chỉ hỗ trợ tối đa ${MAX_FILES} ảnh trong một lần chọn.`);

    const totalBytes = files.reduce((sum, file) => sum + Number(file.size || 0), 0);
    if (files.some(file => Number(file.size || 0) > MAX_FILE_BYTES)) {
      throw new Error("Mỗi ảnh tải lên không được vượt quá 512 MiB.");
    }
    if (totalBytes > MAX_TOTAL_BYTES) throw new Error("Tổng dung lượng thư mục vượt quá 1024 MiB.");

    const relativePaths = files.map(relativePathFor);
    if (relativePaths.some(relativePath => !relativePath || relativePath.split("/").length < 2)) {
      throw new Error("Trình duyệt không trả về relative folder paths. Hãy chọn lại bằng nút thư mục.");
    }
    const roots = relativePaths.map(relativePath => relativePath.split("/")[0]);
    const folderName = roots[0];
    if (roots.some(rootName => rootName.toLowerCase() !== folderName.toLowerCase())) {
      throw new Error("Hãy chọn một thư mục duy nhất mỗi lần quét.");
    }

    const FormDataCtor = dependencies.FormDataCtor || (typeof FormData !== "undefined" ? FormData : null);
    const fetchImpl = dependencies.fetchImpl || (typeof fetch === "function" ? fetch : null);
    if (!FormDataCtor || !fetchImpl) throw new Error("Trình duyệt hiện tại không hỗ trợ tải thư mục vật liệu.");

    const formData = new FormDataCtor();
    formData.append("folder_name", folderName);
    formData.append("relative_paths_json", JSON.stringify(relativePaths));
    files.forEach(file => formData.append("files", file, file.name));

    const response = await fetchImpl("/api/material/scan-browser-folder", {
      method: "POST",
      body: formData,
    });
    const result = await response.json();
    if (!response.ok || !result?.success) {
      throw new Error(result?.detail || result?.error || "Không thể quét thư mục đã chọn.");
    }
    return result;
  }

  return { isSupportedImageFile, scanSelectedFiles };
});
