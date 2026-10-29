# Material Studio implementation completion

Plan: `docs/superpowers/plans/2026-10-18-material-studio-next-plan.md` and its A/B/C child plans.  
Status: **local implementation and portable release candidate complete**. User approval was received on 2026-10-18; work continued in the current feature-branch checkout to preserve existing uncommitted Studio changes.

## Delivered

- Scene `wood_corner` is the default for new previews and renders. It keeps the older neutral Studio preset, places the sphere toward the lower right, and lights from the right. Both scene presets now fit the active model to 1:1, 4:3, 16:9 and 9:16; auto-framing is shared by the browser camera and Cycles, while an explicitly adjusted camera is preserved.
- Source identity is kept separately from user-edited maps. Same material IDs from different source folders stay distinct. Single and batch output paths preserve the original folder hierarchy, use the chosen material name for PNGs, reserve collision-safe run folders, and retain completed batch images after failure or cancellation.
- Preview controls keep Base Color, height/bump, normal, and noise separate. Per-material texture scale is 1.0×–3.0× in 0.1 steps; 2× enlarges the grain. Noise targets stay selectable, and the detailed material inputs remain available.
- Interactive path tracing, denoising checkpoints, camera orbit/zoom, settled Cycles quality profiles, cancellation, and sample-based progress are implemented. Upscaling releases its loaded model before material rendering.
- Export adapters/reporting distinguish direct, approximate, baked, and unsupported controls for Corona Physical/Legacy, V-Ray 3ds Max, SketchUp fallback, and D5 PBR. No speculative V-Ray SketchUp `.vrmat` or native D5 file is emitted.
- UI badge remains v1.2; the batch-render and material-export buttons share a compact right-aligned row. The path-tracer bundle was rebuilt after the final light-direction changes.
- Portable runtime files were synchronized through an explicit allowlist. The candidate ZIP is `Upgrade4K_Portable_v1.2_candidate.zip`; it excludes personal `data`, `inputs`, `outputs`, `sample` and `temp` folders and the unauthenticated public-tunnel launcher. Existing `Upgrade4K_Portable.zip` remains unchanged.

## Verification evidence

- Python suite: **90/90 passed** on source, the synchronized portable folder, and the final ZIP extracted to `temp/U4K12X`.
- Node tests: **5/5 passed** on source and final ZIP extraction. `node --check` passed for `app/static/app.js` and `material-camera-framing.js`; the bundled path tracer runtime remained hash-matched.
- Final extracted candidate answered HTTP **200** on localhost and `/api/ping`, and served the v1.2 page. Its runtime completed a **512×512, 64-spp** Cycles render on the NVIDIA RTX 3050 in **2.871 s**, with no warnings.
- Aspect regression matrix: **8/8 Cycles renders** across `wood_corner` and `studio` at 1:1, 4:3, 16:9 and 9:16 (32 spp each), no warnings. The previous square/portrait clipping is fixed. Contact sheet: `temp/material_scene_aspect_matrix_final/aspect_contact_sheet.png`.
- Final Balanced preview on the same RTX 3050 completed at **1920×1080, 256 spp in 22.389 s**, using `wood_corner`, with no warnings. The frame keeps the sphere fully visible; output: `temp/material_previews/ba67afdfe2c2479d83fa4aefddcf5684/1.png`.
- Deterministic synthetic-map benchmark: **7 renders, 512×512, 64 spp, 19.265 s total** on the RTX 3050. VRAM telemetry was unavailable. Brightness and edge metrics are comparison signals, not a perceptual percentage.
- Matched 1024-spp denoised reference at the same 512×512 dimensions, scene hash, and maps took **112.257 s** for seven fixtures. The 64-spp candidate averaged **47.641 dB PSNR** against that reference (range 46.251–49.303 dB). This pixel-error result is limited to the synthetic benchmark and does not prove user-perceived 80–90% similarity.
- Candidate ZIP contains **22,012 files / 5,798,606,720 bytes**. Archive inventory found no unsafe paths, missing runtime entries, sample maps, user databases, render folders, or public tunnel launcher. It was extracted at a different path and passed the above checks. The existing ZIP remains unchanged at 3,324,869,373 bytes, timestamp 2026-10-15, SHA-256 `AE8BEAD354CD2FFA2A7B143D5EA868BA23B6E8C3E0A0EB584A365E28F195483D`.

## Remaining external acceptance

- No 3ds Max, Corona, V-Ray, SketchUp, or D5 host is installed here. Generated scripts/packages have local tests but have not been imported and rendered by those hosts or certified for a specific host version.
- The user's 80–90% realtime-versus-final target has not been assigned a valid score. The local renders used controlled synthetic or sample maps, not the same user reference scene in both engines; perceptual acceptance still needs paired same-map/same-camera images and human review.
- The GPU checks used one Windows RTX 3050 6 GB system. A second 6 GB card, driver, and clean Windows machine remain untested.
- Cycles framing was visually checked at all four aspect ratios for both presets. The new browser auto-fit has unit tests and syntax checks, but a fresh browser screenshot check was blocked because Computer Use could not determine the active Edge URL. Browser zoom, hidden-tab/device-loss behavior, and the full interactive workflow remain open.

These items require the target software/hardware or paired user material inputs; they are recorded as limits and are not represented as verified functionality.
