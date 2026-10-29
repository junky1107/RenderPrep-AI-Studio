# Material Studio Render Quality Implementation Plan — Follow-up

> **Execution record:** The v1.2 implementation and local quality checks are complete. The additional aspect-camera regression was fixed and verified with 8 Cycles renders across two presets and four ratios. Full measurements, the candidate ZIP state, and the unmeasured 80–90% target are recorded in `docs/rendering/material-studio-acceptance.md`.

**Goal:** Tăng độ rõ chi tiết và độ nhất quán preview/final bằng phép đo và ảnh đối chiếu.

**Architecture:** Responsive browser frame trong khi thao tác; Cycles preview sau idle dùng cùng SceneSpec/material như ảnh cuối. Quality profile chỉ thay sampling, resolution, denoising/filtering, không đổi vật liệu.

**Tech Stack:** Blender 4.5.14/Cycles/OIDN, Three.js, Python/Pillow; công cụ đo ảnh offline dùng NumPy nếu đã có trong môi trường kiểm thử.

**Spec:** `2026-10-18-material-studio-next-plan.md`; this plan supersedes the earlier proposal. See its acceptance report for local evidence and open host/device checks.

## Global Constraints

Áp dụng constraints kế hoạch tổng. GPU 6 GB là cấu hình nghiệm thu; không hứa tốc độ/80–90% khi chưa đo. Không thêm sharpness, AI hay displacement để thay thế chất lượng lấy mẫu.

## Review Focus

Chi tiết bị denoise xóa; fullscreen kéo giãn 1280 px; stale frame; memory tăng theo batch; metric tốt nhưng highlight/vân sai — B1/B2/B3.

## B1 — Baseline có thể lặp lại

**Files:** create `tools/benchmark_material_quality.py`, `tests/fixtures/material_quality/cases.json`; update `docs/rendering/material-studio-acceptance.md`. Không đưa map cá nhân vào Git.

**Interface:** CLI `python tools/benchmark_material_quality.py --cases tests/fixtures/material_quality/cases.json --output <dir> --profile baseline|candidate|reference`; ghi manifest thông số, phiên bản, thời gian, dimensions, map hashes, seed, device, file paths, peak memory nếu backend cung cấp.

- [ ] Tạo sáu case: gỗ sáng vân mảnh, gỗ tối, rough cao, rough thấp, bump cao với normal, noise vào roughness/refraction; thêm test chức năng cho mọi cổng noise, opacity và IOR biên.
- [ ] Dùng camera/crop/maps giống nhau; baseline bản hiện tại, candidate bản mới, reference final 1024–2048 spp adaptive với raw và denoised. Nếu hai seed reference vẫn khác rõ thì tăng chất lượng reference trước so sánh.
- [ ] Lưu crop 100% vùng vân, highlight, bóng tối, silhouette; so ở native size và cùng kích thước hiển thị. Không dùng ảnh reference của bạn người dùng để chấm sai màu vật liệu khác.
- [ ] Đo thời gian có ảnh đầu, ảnh sạch, đổi thông số, cold/warm start, cancel và VRAM; tách startup, loading, sampling, denoise/save. Đo ít nhất ba lần mỗi cấu hình quan trọng.
- [ ] Ghi SSIM/PSNR toàn khung và từng ROI như tín hiệu bổ sung, không gọi SSIM 0.9 là '90% chất lượng'. Gate cuối là không mất vân/viền, nhiễu còn lại chấp nhận được và người dùng duyệt cặp ảnh.

## B2 — Chất lượng preview thích ứng

**Files:** create `app/material_quality.py`, `tests/test_material_quality.py`, `tests/material_preview_quality.test.js`; modify `app/material_renderer.py`, `app/cycles_render_worker.py`, `app/static/app.js`, `app/material_render_jobs.py`; extend `tests/material_preview_resource_release.test.js`.

**Interface:** `resolve_quality(profile: str, width: int, height: int, device_caps: dict) -> dict`; trả dimensions, max_samples, min_samples, noise_threshold, denoise settings. Profile ban đầu: Fast 128 spp/cạnh 1280, Balanced 256 spp/cạnh 1920, Detail 512 spp/cạnh 2560; dimensions luôn theo viewport x DPR và aspect, không upscale ảnh nhỏ. Đây là cấu hình thử, defaults cuối chọn bằng B1.

- [ ] Test profile không đổi material/scene/camera hash; không vượt render pixel cap; dimensions giữ aspect; request superseded không publish; fallback bộ nhớ không âm thầm đổi final resolution.
- [ ] Test priority: final/batch hủy preview đang chờ/chạy, dispose browser pathtracer, trả GPU; xong job khôi phục preview với revision hiện tại. Hidden tab/session close dừng công việc thừa.
- [ ] Xác nhận FAIL cho trường hợp mới; triển khai profile và preview sau idle 650 ms hiện có. Chỉ render profile đã chọn một lần sau idle; không mặc định render 128 rồi 256 rồi 512 vì mỗi process mới bắt đầu sampling lại.
- [ ] OOM preview: một lần retry giảm dimensions/profile có thông báo; không lặp vô hạn. OOM final: giữ thông số và báo lựa chọn retry, không tự hạ chất lượng ảnh người dùng đã yêu cầu.
- [ ] Nếu startup/reload chiếm phần lớn latency, làm probe persistent worker riêng trước tích hợp: structured request có revision, hủy đúng worker do app tạo, restart sau crash, clear cache khi final/batch; chỉ giữ nếu latency cải thiện và không tích lũy VRAM sau 20 lượt đổi vật liệu. Không hứa progressive sample reuse nếu chưa có bằng chứng.
- [ ] Chạy focused Python/Node tests PASS, browser test kéo/zoom/chỉnh liên tục rồi chờ ảnh chuẩn; ghi latency thực tế, không ghi nhãn realtime cho bước render kéo dài mà không có phản hồi.

## B3 — Giữ chi tiết ảnh cuối

**Files:** modify `app/cycles_render_worker.py`, `app/material_renderer.py`, `app/static/index.html`, `app/static/app.js`; extend B1 benchmark và `tests/test_material_render_process.py`.

- [ ] Xác minh thực tế OIDN High/Accurate/RGB_ALBEDO_NORMAL, AgX, threshold hiện có 0.01 preview/0.005 final. Không làm lại thành một 'tính năng mới'.
- [ ] Thử threshold 0.005/0.0025 và cap 512/1024 cho final; đối chiếu raw + denoised để phân biệt nhiễu Monte Carlo với bump/noise thật. Tăng sample khi cần, không xóa micro-detail bằng blur.
- [ ] Thử pixel-filter width hiện tại so với 1.0/1.5 px nếu phiên bản Blender hỗ trợ; kiểm tra texture Linear so với lựa chọn nội suy hỗ trợ trên vùng thu nhỏ/xiên. Giữ anti-aliasing, loại phương án gây moiré/ringing hoặc highlight nhấp nháy.
- [ ] Xác minh sRGB cho base color, Non-Color cho map dữ liệu, normal orientation/strength, actual texture resolution và UV transform. Mọi thay đổi semantics vật liệu phải được ghi riêng, không gộp vào preset chất lượng.
- [ ] Giữ ánh sáng/view transform đồng nhất giữa preview/final; thử ánh sáng preset mới theo A3. Exposure/tone look là tùy chọn chung có lưu snapshot, không tự đổi theo màu từng vật liệu trong batch.
- [ ] Thêm PNG 8-bit cho xem/chia sẻ và PNG 16-bit cho chỉnh hậu kỳ; default 8-bit cho phiên mới, giữ lựa chọn phiên cũ. Test decoded dimensions, bit depth, metadata và hình không đổi bố cục. Không hứa giảm dung lượng cố định hay 16-bit luôn nét hơn.
- [ ] Gate: candidate có cải thiện được chỉ ra trong crop, không regression ở cả sáu case; paired preview/final có cùng camera/material/light/transform. Trình người dùng duyệt ảnh A/B sau khi đo, không chỉ báo số samples.

**Gate B:** báo cáo ảnh trước/sau, timing + memory trên GPU thực tế, không leak/crash khi chạy lặp; mục tiêu 80–90% là đánh giá cảm nhận sau settle, không cam kết cùng chất lượng khi đang orbit.
