# RenderPrep AI Studio v1.0

**100% Offline 4K/8K AI Upscaler, Smart Object & Corner Eraser, Precision Batch Crop/Downsize & 3D Material Studio for Windows 10/11.**

Powered by **ONNX Runtime DirectML** — runs GPU-accelerated on **NVIDIA GeForce, AMD Radeon, and Intel Arc/Iris** GPUs (with automatic CPU fallback), packaged as both a **Microsoft Store MSIX** app and a slim **Portable** edition.

---

## Core Features

1. **4K / 8K AI Super-Resolution (Zero Color Drift)**
   - Bundles 4 ONNX upscalers: `4x-UltraSharp`, `RealESRGAN_x4plus`, `RealESRGAN_x4plus_anime_6B`, and `realesr-general-x4v3`.
   - YCbCr Chroma Lock & LAB Reinhard color preservation modes + Glass & Crystal specular enhancement.
   - Single and Batch processing with interactive Before/After comparison slider.
2. **Smart Object & Corner Eraser (`Big-LaMa` ONNX Offline)**
   - Reconstructs corners, edges, and textures using Smart ROI Cropping + feathered alpha compositing (100% of unmasked pixels remain bit-exact untouched).
   - **Single mode:** Brush/Eraser painting (`[` / `]`, `Ctrl+Z`), 4-corner presets, optional chain to 4K Upscaler.
   - **Batch mode:** Drag a selection box directly on the sample image OR brush-paint across the entire queue.
3. **Batch Crop & Color-Accurate Downsize**
   - Exports full-resolution, 1:1 cropped, and Photoshop-grade quantized downsized images while preserving subfolder trees.
4. **3D Material Studio**
   - Interactive PBR preview, bundled headless Blender Cycles reference renderer, and 1-click material library export scripts for **3ds Max (Corona / V-Ray), SketchUp, and D5 Render**.
5. **Standalone Desktop Window & Bilingual UI (`EN | VI`)**
   - Opens as a dedicated Windows desktop app window (`RenderPrepAIStudio.exe`) with dynamic loopback port and automatic clean shutdown.
   - Instant `EN | VI` language toggle in the header (default: English).

---

## Building the Microsoft Store MSIX Package

```powershell
# 1. Replace --identity-name and --publisher with your exact Microsoft Partner Center values:
.\Upgrade4K_Portable\python_embeded\python.exe tools\build_msix.py `
  --identity-name "YourPartnerCenter.RenderPrepAIStudio" `
  --publisher "CN=XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX" `
  --version "1.0.0.0"
```

Output package: `dist\RenderPrepAIStudio_1.0.0.0_x64.msix` (ready to upload directly to **Microsoft Partner Center → MSIX or PWA app**).

---

## Website, Privacy Policy & Support (GitHub Pages)

Static pages live in `docs/`:
- `docs/index.html` — Product Overview (EN / VI)
- `docs/privacy.html` — 100% Offline Privacy Policy (for Microsoft Store submission)
- `docs/support.html` — Support & Open-Source Licenses

Enable **GitHub Pages** in Repository Settings → **Pages** → Source: **Deploy from a branch** → Branch: `main`, Folder: `/docs`.
