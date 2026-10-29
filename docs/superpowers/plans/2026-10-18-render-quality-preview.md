# Material Studio Render Quality Implementation Plan

> **Implementation status:** Code integration and portable-folder sync are complete. Visual/performance acceptance remains pending on the user's target GPU.

**Goal:** Preserve freely adjustable material appearance while improving resolved detail, noise, and preview fidelity to final renders.

**Architecture:** Keep responsive browser interaction, then automatically produce a Cycles preview after interaction settles. Preview and final render share scene, material, camera and color-management construction. A persistent Blender worker is conditional on measured latency, reliable cancellation and memory behavior; it is not assumed to provide continuous viewport streaming.

**Tech Stack:** Existing Three.js/WebGL preview, bundled Blender Cycles, Python job manager and GPU scheduler, Cycles OpenImageDenoise where supported, existing browser UI.

**Spec:** Design brief and acceptance requirements below, based on the user's 2026-10-18 request.

## Design brief

- Quality means readable fine texture, clean silhouettes and stable specular detail, not forcing every material into the reference image's appearance.
- Keep Level, Rough, Bump, IOR, separate maps, flexible Noise routing, Physical/Legacy options and per-material grain scale.
- Target perceptual preview fidelity of 80–90% to final output after settling. This is a user acceptance target, not a measured percentage or a guaranteed frame rate.
- Preserve the user's settings during quality tuning. Do not silently lower bump, alter roughness, brighten maps, or synthesize detail.
- Final render remains the quality reference; matching a deficient final image is not sufficient.

## Global constraints

- Windows portable, GPU baseline 6 GB VRAM; no installed 3ds Max/Corona required.
- Material work has priority over upscaling; final/batch renders suspend interactive GPU refinement.
- Preserve existing library export, filenames, progress and cancellation behavior.
- No AI upscaling or generative enhancement in material evaluation.
- Confirm capabilities of the bundled Blender before using newer API properties; no implicit dependency upgrades.
- Do not promise Corona shader identity or instantaneous clean Cycles updates.

## Observed baseline

- Browser: WebGLPathTracer with 1024 spp cap, color-only DenoiseMaterial, ACES, directional/point lights. Dynamic low resolution is enabled at 0.25; investigate whether it is visible during settled frames before blaming it.
- Final: Cycles with denoising enabled, AgX Medium High Contrast, area lights, RGB16 PNG.
- Latest inspected output is 4096 x 4096 RGB16 PNG, 86.75 MB; file size is not a quality metric.
- Texture loader sets mipmaps and anisotropy. Verify actual path-tracer texture packing/sampling before assuming these settings affect final shader sampling.

## Review focus

1. Rapid material/camera changes must never display a stale render as current.
2. Denoising must preserve real fine detail across rough and glossy settings.
3. GPU use, worker crash and cancellation must not block final or batch jobs.
4. Portability includes missing backend features and limited memory, not just copied files.
5. Preview comparison must use identical crops, transforms and settings; whole-image metrics must not hide local failures.

## Task 1: Establish visual and performance baselines

**Files:** Create `tools/benchmark_material_quality.py`; extend `docs/rendering/material-studio-acceptance.md`.

- [ ] Capture source texture dimensions/bit depth and effective render settings, plus Blender/backend versions.
- [ ] Capture raw and denoised images for several saved materials: fine grain, broad grain, matte, glossy and strong bump; include nonzero Noise routing cases.
- [ ] Compare 1:1 crops of texture, highlight, shadow and silhouette. Compare at native resolution and common display resolution.
- [ ] Render paired tests with fixed settings/seeds and higher sample references; use independent seeds for residual-noise evaluation.
- [ ] Measure cold start, warm repeat, time to first useful image, settled image latency and peak memory on RTX 3050 6 GB.
- [ ] Check texture resampling, browser drawing-buffer/CSS sizes, dynamic low-res restoration and denoiser fallback. Do not prescribe sharpening until the loss source is identified.

**Gate:** A reproducible baseline with artifacts and a ranked cause assessment, not screenshots alone.

## Task 2: Improve and share the final-quality pipeline

**Files:** Refactor shared scene construction from `app/cycles_render_worker.py` into `app/material_scene.py`; update `app/material_renderer.py`; create `tests/test_material_scene.py`.

**Interface:** `build_scene(spec: dict, quality: dict)` returns the existing scene/device information; quality overrides may change resolution, sampling and denoising, never material/camera/light values.

- [ ] Add meaningful tests for identical material/scene values across preview/final profiles and preservation of selected map routes.
- [ ] Establish one scene specification for material, mapping, camera, environment, light sizes/powers and view transform.
- [ ] Explicitly configure supported denoiser, guiding passes, prefilter and quality. Benchmark OIDN settings against raw/high-sample references; built-in Cycles denoising already exists.
- [ ] Introduce adaptive sampling with explicit minimum samples, noise threshold and maximum samples. Initial experiments: final threshold 0.005–0.01 and cap 512–2048; these are tuning ranges, not certified defaults.
- [ ] Audit texture interpolation and pixel filter. Preserve anti-aliasing; do not disable filtering globally for apparent sharpness.
- [ ] Keep source maps at required resolution; correctly distinguish sRGB color from non-color data and preserve supported high-bit-depth inputs.
- [ ] Offer RGB8 PNG for normal viewing and RGB16 for editing; keep output dimensions explicit. No lossy processing of evaluation previews.
- [ ] Run focused tests and image comparisons; retain settings only if detail/noise improves across the test matrix.

## Task 3: Prove a Cycles preview service before integrating it

**Files:** Create `app/material_preview_worker.py`, `app/material_preview_service.py`, `tests/test_material_preview_service.py`; integrate `app/gpu_scheduler.py`.

**Interface:** `request_preview(session_id, revision, snapshot, quality)`; frames carry session ID, revision, settings hash, dimensions, stage and image location. Only latest revision may be published.

- [ ] Test superseded requests, session close, worker crash, timeouts and final-render priority before implementation.
- [ ] Prototype a persistent Blender process that accepts bounded structured requests and retains shared scene data. Reuse textures/materials where safe; avoid arbitrary code execution and arbitrary client-selected filesystem paths.
- [ ] Start with completed low-resolution renders, not an assumption that Python render handlers can stream Render Result pixels during rendering.
- [ ] Benchmark one quick pass followed by one refined pass. Separate renders restart samples; account for that cost explicitly.
- [ ] Use persistent data only if measured beneficial; it consumes memory and is not itself a persistent-process solution.
- [ ] Supersede queued work immediately; cooperatively cancel where supported. If interruption is unreliable, use bounded jobs and process termination/restart without killing unrelated Blender processes.
- [ ] Release/evict GPU caches before final/batch work; suspend browser path tracing too. A Python semaphore alone cannot control browser GPU usage.

**Gate:** Measured latency and memory on 6 GB GPU plus successful cancel/recovery. If inadequate, expose a user-triggered accurate preview while evaluating a different interactive backend; do not market slow updates as realtime.

## Task 4: Integrate automatic accurate preview

**Files:** `app/main.py`, `app/static/app.js`, `app/static/index.html`, `app/static/style.css`; create `app/static/studio/material-preview-controller.js`.

- [ ] Test latest-revision-only display, slider bursts, material switches and no stale frame after camera motion.
- [ ] During drag/orbit use responsive browser preview. On idle after approximately 300–500 ms debounce, request Cycles preview.
- [ ] Initial experiments: quick preview long edge 640–960 at 32–64 spp; settled preview at actual panel resolution up to 1280 long edge, 128–256 spp. Tune from Task 3 measurements.
- [ ] Preserve last valid clean image only while it is still clearly labeled as updating; use the current interactive view during camera changes.
- [ ] Match camera aspect and crop between preview and final; add a 1:1 detail/region inspection option for assessing fine textures beyond panel resolution.
- [ ] Label states clearly: interacting, updating, accurate preview, paused for render, failed. Never claim denoising success merely because a sample limit was reached.
- [ ] Aim for responsive interaction >=24 fps on the baseline scene, a useful warm preview in 1–3 seconds and refined preview in 3–8 seconds. These are benchmark goals, not promises; record actual results and revise the profile if necessary.

## Task 5: Acceptance and portable delivery

**Files:** `tests/test_portable_material_studio.py`, existing render/job tests, `docs/rendering/material-studio-acceptance.md`; portable copies of changed runtime files.

- [ ] Compare settled Cycles preview against final downsampled to the exact same dimensions and transform. Check 1:1 detail crops separately.
- [ ] Record SSIM as supporting evidence (initial target >=0.95), plus per-region noise/detail differences. SSIM is not a conversion to '90% visual fidelity' and is not a standalone pass criterion.
- [ ] User visual acceptance across matte/glossy/strong-bump materials: no conspicuous shift in brightness, hue, highlight width or texture scale; no erased fine grain or unstable sparkle.
- [ ] Final-quality acceptance uses original-resolution crops and detail retention, not merely a clean preview matching the final.
- [ ] Verify single/batch filenames, progress, cancel, recovery and material priority; run full relevant suite after integration.
- [ ] Run GPU/VRAM and portable smoke tests, including shader warmup and shutdown; state any second-machine validation not yet performed.
- [ ] Sync portable folder, verify hashes; rebuild archive only as part of explicitly included packaging scope and identify its version.

## Alternatives and decision

- Improving only WebGL denoising is cheaper but leaves two shader/light/color implementations to reconcile; not the preferred path to accurate settled preview.
- A native interactive Cycles/other GPU viewport may provide smoother continuous refinement, but is a larger integration and portability project. Reconsider only if the preview-service latency gate fails.
- Recommended sequence: baseline -> improve final pipeline -> preview-service proof -> UI integration -> visual/portable acceptance. Do not implement the entire service before validating responsiveness.

## Current implementation status

- The final and settled-preview image now share the existing Cycles scene/material pipeline. Preview jobs use a bounded, private temporary output route and the existing cancellable render-job queue; the browser accepts only the latest settings revision.
- Cycles now explicitly uses OIDN with accurate prefiltering, high quality, albedo/normal guidance and adaptive sampling. The settled preview is capped at 1280 px and 128 spp; final renders retain their selected resolution, samples and 16-bit PNG output.
- Once the user stops editing, the UI automatically replaces the responsive GPU view with the denoised Cycles preview. During refinement, a throttled WebGL raster stays responsive; camera movement cancels the stale Cycles job and returns to interactive rendering.
- Preview texture requests are lossless and allow up to 4K source maps. Final and batch renders continue using the original map files. The common bump map is included when a material has no private bump map.
- The Cycles preview uses the same USD Shader Ball GLB asset as the material studio when that model is selected, with a procedural fallback if the asset cannot be imported.
- The default scene camera now fits both presets to 1:1, 4:3, 16:9 and 9:16. The browser helper uses the same framing values as Cycles; a manual orbit/zoom is preserved. Python and JavaScript tests plus an 8-render Cycles matrix cover the regression.
- The existing Blender launch cost measured during implementation was about 0.58 seconds, so the preview uses bounded background jobs instead of introducing a persistent Blender process.
- The `Upgrade4K_Portable` runtime folder is synchronized, including the bundled path tracer and UI cache-busting version `20261018.2`; the visible app badge remains `v1.2`.
- The final candidate `Upgrade4K_Portable_v1.2_candidate.zip` has been rebuilt, extracted and passed 90 Python tests, 5 JavaScript tests, HTTP checks and a 512×512/64-spp GPU render on the RTX 3050. The existing portable archive was left unchanged.
- The requested 80–90% visual target has not been measured or claimed. It still needs side-by-side material/crop review and latency/VRAM measurements on the user's target GPU, including a second 6 GB portable machine. A fresh visual screenshot of the new browser aspect-fit could not be captured because the automation tool could not determine the active Edge URL.

## Technical references

- https://docs.blender.org/manual/en/5.0/render/cycles/render_settings/sampling.html
- https://docs.blender.org/manual/en/4.4/render/cycles/render_settings/performance.html
- https://www.openimagedenoise.org/documentation.html

These describe capabilities; the bundled runtime still requires capability checks and measurements.
