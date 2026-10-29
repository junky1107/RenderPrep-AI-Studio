# Final Render Quality & Controls — Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task. Checkboxes track implementation, not work completed while writing this plan.

**Goal:** Cải thiện ảnh Cycles final: màu gỗ rõ, phản xạ có hình dạng, bump vừa phải; người dùng chỉnh và lưu được ánh sáng, UV và tone mapping.

**Architecture:** Một cấu hình scene có version được chuẩn hóa ở backend, đóng băng trong render job và dùng chung cho Cycles preview/final/batch. UV và bump thuộc từng vật liệu; ánh sáng và màu ảnh thuộc scene. Thêm preset riêng để giữ khả năng quay lại kết quả cũ.

**Tech Stack:** Python, Blender/Cycles, Three.js, JavaScript, JSON, SQLite render jobs; Windows portable.

**Spec:** Yêu cầu người dùng ngày 2026-10-21: tự chọn bộ mặc định hợp lý cho lighting/UV/tone mapping, cung cấp điều khiển để chỉnh lại, lập kế hoạch trước. Đặc tả cụ thể nằm trong tài liệu này. Đây là kế hoạch cải thiện ảnh final, không phải chỉ sửa preview.

## Global Constraints

- Đã triển khai và kiểm chứng bộ mặc định trên source và bản portable; kết quả, số đo và giới hạn được ghi trong `docs/render-quality/wood-product-v1-validation.md`.
- Không sửa texture gốc, không hạ Base Level hàng loạt để làm ảnh tối đi.
- Không cam kết giống Corona khi chưa có cùng scene, camera, mapping và color pipeline. Corona dùng làm tham chiếu thị giác.
- Giữ preset `wood_corner` và hành vi dữ liệu cũ; thêm `wood_product_v1`. Chỉ scene mới dùng preset mới mặc định. Có nút chọn preset mới cho scene hiện có.
- Preview Cycles và final dùng cùng cấu hình; raster là xem nhanh, không hứa màu giống tuyệt đối.
- Không tự ghi đè output tham chiếu hoặc thay đổi mọi vật liệu trong thư viện.
- Giữ các thay đổi có sẵn trong workspace; đóng gói portable chỉ sau kiểm chứng nguồn.

## Review Focus

1. Dữ liệu cũ thiếu trường mới: giữ diện mạo cũ, không âm thầm đổi bump/ánh sáng (Task 2).
2. UV lệch giữa lưu/mở, preview, final, batch, đặc biệt góc xoay sàn (Task 3).
3. Sửa slider trong lúc batch chạy: ảnh đã xếp hàng vẫn dùng snapshot cũ (Task 4).
4. Giá trị vô hạn, enum lạ, trường tùy ý: từ chối trước khi chạy Blender (Task 2).
5. Portable khác source hoặc render hỏng nhưng báo thành công: kiểm tra artifact và cấu hình thực tế (Task 6).

## Bằng chứng hiện tại và ưu tiên

- Ảnh final đã xem: `Upgrade4K_Portable/outputs/material_renders/sample/21006/21006-render-3dsmax.png`. Ảnh sáng, ấm, phản xạ rộng và bump rõ hơn ảnh KES.
- `wood_corner` hiện có key 2200 W, đèn DISK đường kính 12 m, world strength 0.65; sphere bán kính 0.48 m. Đây là ứng viên gây phản xạ rộng/phẳng, cần A/B để xác định đóng góp.
- Bump Distance cố định 0.0008 m; bump amount là hệ số riêng, không phải đơn vị Corona.
- Cycles đang dùng AgX + Medium High Contrast, exposure 0. Không có bằng chứng đủ để kết luận double gamma.
- Browser có logic tiling/rotation nhưng `material_renderer.py` chưa chuyển đầy đủ sang worker. Điều khiển UV cũng chưa đầy đủ trên UI.
- Màu đèn còn lấy từ environment preset bằng logic riêng; phải đưa vào cấu hình đã resolve để tránh màu ẩn.
- Sample có diffuse dọc 6750 × 12000 và bump vuông riêng; không được tự suy ra chúng cùng tỷ lệ vật lý hoặc căn chỉnh pixel.

## Bộ mặc định được chọn

Các số dưới đây là bộ khởi đầu có chủ đích, chưa phải kết quả hiệu chuẩn. Sau Task 5, chỉ đổi mặc định nếu ảnh đối chứng chứng minh cần đổi và ghi lại giá trị cuối.

| Nhóm | Mặc định `wood_product_v1` | Điều khiển |
|---|---|---|
| Hình học/camera | Giữ sphere, room và camera hiện tại của `wood_corner` | Dùng camera/model controls hiện có; reset theo preset |
| Đèn chính | DISK, 700 W, đường kính 2.5 m; vị trí [2.8, 3.8, 2.8], target [0.25, 1.1, 0] | Power 0–3000 W; đường kính 0.2–12 m |
| Đèn bù | DISK, 50 W, đường kính 3.6 m; vị trí [-2.8, 2.7, 2.2], cùng target | Power 0–1000 W; đường kính 0.2–12 m |
| Đèn viền | Tắt: 0 W; giữ vị trí/size hiện tại | Nâng cao: power 0–1000 W |
| Màu đèn | RGB tuyến tính [1, 1, 1] cho cả ba đèn | Nâng cao: color picker sRGB, chuyển sang linear đúng một lần |
| Hướng đèn | 75°, giữ quy ước xoay quanh Y hiện có | 0–360°, bước 5° |
| Môi trường | Màu linear [0.18, 0.18, 0.18], strength 0.20 | Strength 0–1.5; màu ở phần nâng cao |
| Tone mapping | AgX, `AgX - Medium High Contrast`, exposure 0 EV, gamma 1 | Exposure -3…+3 EV, bước 0.1; chọn look từ danh sách runtime hỗ trợ |
| UV vật liệu | U=1, V=1, rotation=0°, texture_scale=1 | U/V 0.1–12; rotation -180…180°; giữ scale cũ 1–3 |
| UV phòng | Repeat U=5, V=3; sàn xoay thêm 90° | Repeat U/V 0.1–12, độc lập với UV vật liệu |
| Height bump | Base distance 0.4 mm, amount 0.5 cho fixture 21006 | Distance 0–2 mm, bước 0.05; amount 0–1 |
| Final | 2048², Cycles 512 samples tối đa, tối thiểu 64, noise threshold 0.005, denoise bật, PNG 16 bit | Giữ lựa chọn độ phân giải/samples/bit depth hiện có |

- Quy ước 1 scene unit = 1 m; UI hiển thị mm cho bump, worker đổi sang m. 0.4 mm × amount 0.5 cho biên độ height danh nghĩa 0.2 mm với map 0–1; không phải displacement hình học.
- Material fixture 21006: Level 1, Roughness 0.4, IOR 1.52, Bump 0.5, metalness 0. Không ép các giá trị này lên vật liệu khác.
- Giữ UV 1×1 để không đoán kích thước thật của tấm gỗ. Bổ sung điều khiển và sửa đường truyền UV trước; không tự kéo bump vuông thành diffuse dọc.
- Tăng samples chỉ giảm nhiễu; sửa ánh sáng, UV và bump mới là phần chính của kế hoạch.

## Giao diện và lưu trạng thái

- Panel “Thiết lập render” gồm ba nhóm: **Ánh sáng**, **Màu ảnh**, **UV & bề mặt**. Thông số nâng cao thu gọn mặc định; mỗi slider có ô nhập số và đơn vị.
- Gắn nhãn “Áp dụng cho cảnh” với lighting/tone/room UV; “Vật liệu đang chọn” với material UV/bump. Thao tác áp dụng nhiều vật liệu phải theo lựa chọn hiện có.
- Có “Khôi phục preset” cho scene và reset UV/bump riêng cho vật liệu; reset scene không thay camera người dùng trừ khi chọn reset camera.
- Scene settings hiện lưu trong localStorage theo preset; material UV/bump lưu theo material document. Bộ render job vẫn đóng băng settings vào snapshot. Đồng bộ scene settings riêng vào tệp project chưa được triển khai.
- Khi kéo slider, cập nhật raster nhanh; khi thả, debounce Cycles preview. Thay bất kỳ trường liên quan phải đổi preview snapshot key; bỏ kết quả preview cũ.
- Final và batch chụp cấu hình một lần lúc submit, không đọc slider đang thay đổi trong lúc chạy.

## File map và contract

- `app/static/studio/scene-presets.json`: preset mới, version và defaults.
- `app/material_render_settings.py` (mới): `normalize_render_settings(raw: dict | None, preset_id: str) -> dict`; whitelist, finite numbers, ranges, defaults, version.
- `app/material_scene_spec.py`: resolve validated render settings vào scene và hash. Màu, power, size, world, look, exposure đều nằm trong resolved scene.
- `app/material_renderer.py`, `app/main.py`: thêm `render_settings` xuyên suốt preview/single/batch/legacy endpoint; normalize trước submit và trước renderer.
- `app/cycles_render_worker.py`: đọc resolved scene, UV/bump hợp đồng mới, bỏ hidden overrides cho preset mới; log effective settings và lỗi look không hỗ trợ.
- `app/material_repository.py`: chuẩn hóa/persist params `tiling_u`, `tiling_v`, `rotation` (độ), `bump_distance_mm`; thiếu distance ở dữ liệu cũ tương đương 0.8 mm.
- `app/static/studio/render-settings.js` (mới): state/controller panel độc lập; `app.js` chỉ kết nối selection, preview và submit. `index.html` chứa controls.
- `app/static/studio/material-persistence.js`: save/open scene settings và material params.
- `tools/material_pathtracer_entry.js`: đồng bộ UV/bump và các thông số được backend này hỗ trợ; raster giữ nhãn xem nhanh.

`render_settings` v1 gồm `schema_version`, `lighting` (key/fill/rim power, size, linear color, angle; world color/strength), `color_management` (view_transform, look, exposure), `room_uv` (repeat_u, repeat_v). Không chấp nhận tùy ý Blender property hay đường dẫn từ object này.

`render_settings` được merge vào preset trước khi tính `scene_hash`. UV vật liệu nằm trong material snapshot. Full job hash bao gồm scene, material, camera, quality và đầu vào; sidecar lưu version/hash của texture để phân biệt file cùng tên đã đổi nội dung.

## Task 1 — Lập baseline tái lập

**Files:** tạo `tools/render_quality_comparison.py`, `tests/fixtures/material_render/21006-reference.json`; output dưới `outputs/render_quality_checks/` riêng.

**Interface:** công cụ nhận fixture và output directory, gọi renderer hiện có, ghi cấu hình/phiên bản và ảnh; không sửa texture.

- [x] Tạo fixture dùng đúng hai file sample 21006, material params đã chốt; explicit camera/model/preset/quality. Không dùng shared bump từ selection khác.
- [x] Render baseline preset cũ ở 1024²; lưu artifact và cấu hình thực tế. Giữ ảnh final người dùng cung cấp làm reference riêng vì thiếu metadata để tái tạo chính xác.
- [x] Kiểm tra tool không ghi đè reference; thất bại nếu thiếu texture hoặc render không tạo ảnh hợp lệ.

## Task 2 — Cấu hình scene có version và preset mới

**Files:** scene-presets.json, material_render_settings.py, material_scene_spec.py; tạo `tests/test_material_render_settings.py`.

**Interface:** normalizer như trên trả object chuẩn hóa đầy đủ; `resolve_scene_spec` nhận settings qua override đã validate, không mở rộng thành arbitrary deep merge.

- [x] Viết test: preset mới có key=700, size=2.5, world=0.20, exposure=0; preset cũ giữ 2200/12/0.65. Hash đổi khi exposure/power/room UV đổi.
- [x] Test NaN/Infinity, số ngoài khoảng, trường lạ và version không hỗ trợ bị từ chối; màu cần đúng ba số 0–1.
- [x] Implement normalizer và preset; resolve màu đèn trong scene để worker không áp thêm environment tint.
- [x] Worker áp dụng AgX/look/exposure có kiểm tra; unsupported look trả lỗi rõ trước render, không silently pass.
- [x] Chạy test bằng Python portable; toàn bộ 102 test Python PASS.

## Task 3 — UV và bump nhất quán

**Files:** material_repository.py, material_renderer.py, cycles_render_worker.py, app.js, material_pathtracer_entry.js; tạo `tests/test_material_uv_contract.py`.

**Interface:** material params canonical gồm tiling_u/v, rotation_degrees từ trường `rotation`, texture_scale và bump_distance_mm. Worker đổi độ sang radian một lần.

- [x] Test normalize/save/load giữ U=2, V=0.5, rotation=30°, distance=0.4 mm; thiếu distance ở material cũ giữ 0.8 mm; distance không đổi strength của normal map.
- [x] Truyền đầy đủ params vào worker. UV dùng tâm (0.5,0.5), repeat × tiling / texture_scale rồi xoay quanh tâm; sàn cộng 90°.
- [x] Height đọc Non-Color; base đọc sRGB. Explicit normal vẫn theo quy ước hiện có. Không phát sinh thêm normal từ diffuse khi đã có bump.
- [x] Contract tests PASS; UV probe render ở U=2, V=0.5, rotation=30°, room repeat 4×2 xác nhận worker/final nhận thông số khác mặc định.

## Task 4 — Controls, persistence và snapshot toàn tuyến

**Files:** render-settings.js, index.html, app.js, material-persistence.js, main.py, material_renderer.py; test mới `tests/test_material_render_settings_flow.py`.

**Interface:** controller xuất `getRenderSettings()` trả bản sao, `setRenderSettings(settings)`, `resetSceneSettings()`; payload field thống nhất `render_settings`.

- [x] Thêm panel theo nhóm/range; danh sách look đến từ preset/backend và AgX là mặc định.
- [x] Gắn persistence, reset và preview invalidation. Preset mới áp dụng bump distance 0.4 mm khi tạo material mới; material cũ thiếu trường tiếp tục dùng 0.8 mm.
- [x] Chuyển settings qua preview/single/batch; flow tests xác nhận snapshot đã đóng băng và validation.
- [x] Kiểm thử controller xác nhận edit, giới hạn, reset, lưu theo preset và khôi phục state khi đổi preset. Scene settings lưu localStorage theo preset; chưa gắn riêng vào project document.
- [x] Lưu cạnh PNG một `.render.json` với scene/material/camera/quality, engine, input hashes, output identity; metadata không chứa đường dẫn máy cục bộ.
- [x] Chạy test flow và Node UI controller; tự động kiểm thử đạt. Không ghi nhận phiên kiểm thử thao tác bằng trình duyệt.

## Task 5 — Hiệu chuẩn chất lượng bằng ảnh đối chứng

**Files:** công cụ Task 1; tạo `docs/render-quality/wood-product-v1-validation.md` và contact sheet trong output riêng.

- [x] Render 1024² cùng camera/material: baseline; chỉ đổi lighting; lighting + bump 0.4 mm; preset đầy đủ. Giữ UV/texture/quality đồng nhất.
- [x] Quan sát ảnh A/B; bộ mặc định không cho thấy clipping hoặc highlight quá rộng nên không chạy sweep exposure ±0.5 EV hay key size. Exposure vẫn chỉnh được từ UI và đi vào render snapshot.
- [x] Soi grain/highlight/vùng tối và đo clipping/luminance; không dùng pixel-diff với ảnh KES khác hình học.
- [x] Kiểm tra thêm hai vật liệu 21386/21387; một mẫu có height và normal map. Không có mẫu trung tính riêng trong lần kiểm chứng này; không giảm Level.
- [x] Render preset thắng ở 2048²/512 samples/16 bit trên RTX 3050 và xác minh metadata, preview/final settings flow bằng automated tests.
- [x] Ghi bộ số cuối, output và giới hạn vào report; bộ preset được giữ làm mặc định chọn riêng.

## Task 6 — Đóng gói và nghiệm thu

**Files:** tools/package_material_studio_candidate.ps1 và các file portable tương ứng; chỉ thay packaging khi cần đưa module mới vào.

- [x] Chạy Python unittest discovery (102 tests) và Node tests (6 tests); tất cả PASS.
- [x] Đồng bộ trực tiếp source vào portable candidate; 35 app files và path tracer JS khớp SHA-256. Smoke render chạy bằng bundled Blender/portable runtime.
- [x] PNG portable xác minh 2048×2048, 16-bit RGB; sidecar đúng preset, settings, texture hashes; output render không báo warning. Preview/final settings contract và UV worker được kiểm tra; UI brightness direction chưa được xác nhận bằng một cặp ảnh exposure.
- [x] Bàn giao ảnh A/B, output final, defaults và controls. Preset `wood_corner` giữ nguyên; vật liệu cũ không bị tự đổi bump distance.

## Tiêu chí hoàn tất

1. Có ảnh final mới từ sample 21006 và báo cáo so sánh, thay vì chỉ thay viewport.
2. Ánh sáng/UV/tone/bump chỉnh được, lưu được và thực sự đi tới final/batch.
3. Có preset mới được render kiểm chứng; người dùng thấy rõ những số nào áp dụng cho scene và từng vật liệu.
4. Job có thể tái lập từ snapshot, source và portable đã kiểm chứng; rollback bằng preset cũ.
5. Không coi “sáng giống Corona” là tiêu chí duy nhất: cần giữ màu/vân, phản xạ và chiều sâu phù hợp trên nhiều vật liệu.

**Tự rà soát kế hoạch:** yêu cầu về default → bảng preset/Task 2, quyền chỉnh → Task 4, render final → Tasks 3–6, tương thích dữ liệu cũ → Tasks 2–4. Không cần thêm thông số từ người dùng để bắt đầu triển khai; việc khớp tuyệt đối Corona nằm ngoài phạm vi hiện tại.
