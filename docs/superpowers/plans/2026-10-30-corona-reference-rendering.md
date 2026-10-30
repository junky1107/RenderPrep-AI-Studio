# Corona Reference Rendering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Material Studio tạo ảnh chân thực và có chế độ render Corona native được kiểm chứng với scene Corona tham chiếu; không đánh đồng ảnh gần giống với ảnh khớp reference.

**Architecture:** Giữ WebGL để tương tác, Cycles cho render độc lập. Chuẩn hóa snapshot vật liệu/cảnh và bổ sung adapter Corona qua 3ds Max cho render final. Preview tự động vẫn dùng WebGL/Cycles để không xếp hàng CPU render mỗi lần người dùng kéo thông số. Dùng hàng đợi hiện có; mỗi kết quả công bố engine, phiên bản và cấu hình thực tế.

**Tech Stack:** Python, JavaScript/Three.js, Blender/Cycles, 3ds Max/MAXScript, Corona, SQLite queue hiện có.

**Spec:** Yêu cầu người dùng ngày 2026-10-30 giao quyền chọn giải pháp/đổi engine, yêu cầu lên plan trước. Phần Design bên dưới là đặc tả của kế hoạch. Chưa triển khai runtime trong lượt lập plan.

## Design và lựa chọn kiến trúc

- Mục tiêu chính: ảnh final khớp Corona reference về màu, phản xạ, chi tiết bề mặt, UV, bóng và ánh sáng. Không cam kết cùng từng pixel giữa engine hoặc các lần lấy mẫu ngẫu nhiên.
- Chọn native Corona trong 3ds Max cho chế độ Corona reference: tránh thêm sai khác dịch shader/host. Cần runtime, license hợp lệ và scene chuẩn; không giả định máy người dùng đã có.
- Giữ Cycles: chưa có bằng chứng engine là nguyên nhân ảnh giả; đường vật liệu, UV, ánh sáng và màu còn khác. Nhánh này phải được đánh giá độc lập, không gắn nhãn Corona.
- Không chọn đổi sang renderer thứ ba: vẫn cần hiệu chuẩn shader và scene, không giải quyết yêu cầu khớp Corona trực tiếp.
- Không chọn Corona Standalone làm đường đầu tiên: Chaos ghi nhận một số native host maps không được hỗ trợ hoặc cho kết quả hơi khác. Chỉ khảo sát sau khi bản native đã đạt reference.
- Không mặc định xóa normal toàn thư viện. Map có trong thư mục là tài nguyên có sẵn, không tự động là chủ ý sử dụng của người dùng.
- Tài liệu kế hoạch cũ giữ làm lịch sử. Kiểm tra code hiện tại trước khi thực hiện: UV/crop và render controls đã có, không triển khai lại như thiếu hoàn toàn.

## Bằng chứng và điểm chưa xác nhận

- Checkpoint trước khảo sát: 1e9ddb6. Ảnh app: roughness 0.59, bump dòng 0.26 nhưng preview 0.20; chưa biết snapshot tạo final.
- Ảnh Corona: Level 1, roughness 0.4, bump 0.2, IOR 1.52. Normal và height cùng nối qua CoronaNormal; normal Bitmap tiling 5 x 5, blur 1, Pyramidal. Chưa biết UV base/bump hoặc các strength bên trong CoronaNormal.
- Người dùng xác nhận tone mapping Corona tắt; vẫn cần lưu color-management/camera thực tế, không suy ra toàn pipeline là linear/raw.
- Cycles phối normal và height với cùng tham số bump, có bump distance theo mm. Exporter Corona hiện tính bitmap tiling từ 1/texture_scale, chưa chuyển đầy đủ UV/crop của Cycles.
- Chưa có file scene Max, reference lossless, phiên bản Corona hoặc render đối chứng. Không đủ căn cứ quy lỗi cho bạn người dùng hoặc kết luận normal thừa.

## Global Constraints

- Không sửa texture nguồn, không đổi ngầm tài liệu vật liệu cũ; migration phải tái tạo trạng thái cũ.
- Không bù sai lệch bằng giảm Level/exposure toàn thư viện; không coi tăng samples là sửa shader.
- Không tự mua/cài phần mềm trả phí, không gửi scene/texture sang máy khác. Adapter đầu tiên chạy local; remote rendering là phạm vi riêng.
- Job chọn Corona phải chạy Corona hoặc báo thiếu khả năng; tuyệt đối không âm thầm fallback sang Cycles. Chế độ Corona áp dụng cho render final do người dùng bấm; preview tương tác vẫn là WebGL/Cycles.
- Khóa phiên bản scene, engine, map hash và snapshot cho mỗi lần đối chứng. Không suy ra tiling mọi map bằng 5 chỉ từ ảnh normal.
- Chỉ chạy script do app sinh với dữ liệu đã escape/validate; không thực thi MAXScript tùy ý từ input. Giới hạn đường dẫn, kích thước, thời gian chạy; hủy chỉ process do job sở hữu.
- Giữ ảnh/reference riêng trong outputs hoặc thư mục dữ liệu bỏ qua Git; commit fixture metadata không chứa đường dẫn cá nhân.

## Review Focus

1. Tài liệu cũ có normal+bump phải mở lại cùng trạng thái; test Task 2.
2. Người dùng đổi slider rồi render ngay phải dùng giá trị mới nhất; test Task 2/5.
3. Map có UV riêng hoặc đường dẫn Unicode phải giữ đúng khi export; test Task 3/4.
4. Thiếu license/map, crash hoặc hủy render không được báo completed/đưa ảnh job trước; test Task 4.
5. Reference khác crop/camera/color transform không được dùng pixel metrics để chứng nhận parity; test Task 1/6.

## Task 1: Khóa scene chuẩn và tạo baseline

**Files:** create `app/material_reference.py`, `tools/benchmark_corona_parity.py`, `tests/test_material_reference.py`, `tests/fixtures/material_render/21386-reference.json`; extend `tools/host_validation/material_roundtrip.ms`.

**Interfaces:** `build_reference_manifest(material: dict, scene: dict, engine: dict) -> dict`; `validate_comparison_pair(reference: dict, candidate: dict) -> list[str]` trả lý do không so sánh trực tiếp được.

Ruling: Display-transform differences are recorded in both manifests but do not disqualify final-image measurement; tone mapping/exposure are part of the Corona-to-Cycles calibration. Camera, geometry, lights, environment, resolution, crop, and effective material inputs must still match.

- [x] Viết test hash đổi khi file/map mode/UV/engine/color config đổi; reject missing maps và mismatch camera/resolution/crop; run `python -m unittest discover -s tests -p test_material_reference.py -v`, xác nhận fail trước implementation.
- [x] Implement manifest gồm map roles/hash/dimensions/color interpretation, effective params, geometry/UV, lights, camera, display transform, engine version, seed/sampling/denoise và scene hash.
- [ ] Thu thập scene Max + textures, reference PNG/EXR và version từ người dùng/bạn của người dùng; kiểm kê local runtime mà không cài hay kích hoạt license. Không giả định screenshots đủ để dựng đúng scene.
- [x] Dùng fixture 21386 Level=1, roughness=0.4, bump=0.2, IOR=1.52 làm ca đối chứng; ghi normal UV=5x5 là giá trị quan sát, chưa áp vào base/bump. Export dữ liệu thực từ scene để điền các trường thiếu.
- [ ] Render Corona reference hai lần để đo sai khác do sampling; lưu baseline app cùng manifest. Nếu chưa có scene, tiếp tục Task 2/3 và adapter tests nhưng không chứng nhận parity.
- [ ] Chạy lại test, review fixture/provenance và commit task.

## Task 2: Một trạng thái vật liệu nhất quán và bật/tắt map rõ ràng

**Files:** create `app/material_surface.py`, `app/static/studio/material-surface.js`, `tests/test_material_surface.py`, `tests/material_surface.test.js`; modify `app/material_repository.py`, `app/material_renderer.py`, `app/cycles_render_worker.py`, `app/static/app.js`, `app/static/index.html`, `app/static/studio/material-persistence.js`, `tools/material_pathtracer_entry.js`.

**Interfaces:** `resolve_surface(material: dict) -> dict` trả `{schema_version: 2, mode, maps, normal_strength, height_amount, height_distance_mm}`; mode enum `flat|height|normal|combined`. Mỗi map lưu `enabled`, `uv`, `color_space`, `normal_convention` khi áp dụng. JS `resolveSurface(material)` cùng fixture semantics.

- [x] Viết test migration tài liệu cũ giữ đúng effective maps; map disabled không đi vào resolver đầu ra; phát hiện file mới không đổi mode đã lưu; dữ liệu NaN/Infinity bị từ chối. Chạy Python test mới và `node --test tests/material_surface.test.js`, xác nhận fail trước khi implement.
- [x] Implement resolver/migration; tách normal strength và height strength, giữ compatibility conversion rõ ràng từ bump cũ. Map mới phát hiện chỉ xuất hiện ở danh sách tài nguyên; trạng thái bật được thể hiện rõ.
- [x] UI cho chọn mode và hai cường độ riêng. Một updater được gọi từ drawer và panel; lưu trạng thái đồng bộ trong bộ nhớ trước khi render snapshot và flush hàng đợi lưu trước request.
- [x] Test chỉnh bump 0.26 -> 0.20 trước khi tạo snapshot và mở lại cả bốn mode; browser e2e toàn bộ UI được giữ cho Task 6.
- [x] Chạy tests mới và persistence/render-settings tests hiện có; review diff và commit Task 2.

## Task 3: Đồng nhất UV, map interpretation và export

**Files:** modify `app/material_exporter.py`, `app/cycles_render_worker.py`, `app/material_renderer.py`, `app/static/studio/material-uv-mapping.js`, `tools/material_pathtracer_entry.js`; create `tests/test_material_surface_export.py`; extend `tests/test_material_uv_contract.py`, `tests/cycles_material_uv_probe.py`, `tools/host_validation/material_roundtrip.ms`.

**Interfaces:** consume `resolve_surface`; create `resolve_map_uv(surface: dict, role: str, geometry_role: str) -> dict` trong `app/material_surface.py`, trả repeat U/V, rotation, pivot/crop và UV channel. UV riêng chỉ override khi được lưu rõ ràng.

- [x] Viết fail tests cho base 1x1, normal 5x5, height 2x3, rotation 90, crop lệch tâm và map disabled; kiểm tra effective mapping qua export, không chỉ tìm chuỗi.
- [x] Implement cùng quy ước mapping cho preview/Cycles/Corona export; preset legacy giữ behavior cũ. Crop được mã hóa vào tiling/offset của bitmap; channel không được preview hỗ trợ sẽ báo rõ.
- [ ] Set/đọc lại color interpretation và CoronaNormal parameters qua host script; code đã sinh readback/log nhưng chỉ được đánh dấu xong sau khi chạy host. Test map đường dẫn có khoảng trắng/Unicode/dấu quote.
- [ ] Probe checker bất đối xứng trong Cycles và Max; verify cả UV trên vật thể và map-level transform. Kiểm chứng native normal convention bằng texture mẫu có hướng rõ ràng.
- [x] Chạy Python export/UV tests, Blender probe và review diff; native host probes remain pending until 3ds Max/Corona is installed. Commit task.

## Task 4: Backend Corona native có kiểm soát

**Files:** create `app/material_render_backend.py`, `app/corona_render_worker.py`, `tools/host_validation/corona_render_job.ms`, `tests/test_corona_render_backend.py`; modify `app/material_renderer.py`, `app/material_render_jobs.py`, `app/config.py`.

**Interfaces:** `probe_corona_runtime() -> dict` trả executable/version/status/reason; `render_corona(snapshot: dict, progress: Callable, cancel_event: threading.Event) -> dict`, tương thích callback renderer của queue hiện có. Snapshot có `engine=corona_max|cycles`, `reference_scene_id` ánh xạ tới scene local đã đăng ký.

- [x] Viết fake-process tests cho success, missing runtime/license, missing map, timeout, cancel, crash, output thiếu, đường dẫn ngoài job root và Unicode; chạy `python -m unittest discover -s tests -p test_corona_render_backend.py -v`.
- [ ] Thực hiện smoke spike trên runtime Max/Corona được cài hợp lệ để chốt launcher/API theo phiên bản thực, lưu command và kết quả. Không có runtime thì giữ integration gate pending, không đánh dấu hỗ trợ native hoàn tất.
- [x] Implement adapter cho scene studio đã đăng ký: chép texture vào job workspace, đặt meter units/camera/area lights, nối Physical material và map UV, launch process arguments không shell interpolation; script đọc lại các property trọng yếu và worker xác minh output/manifest. Ánh sáng đang được ánh xạ từ watt sang lumen xấp xỉ; chưa coi là cùng lighting với scene Corona bên ngoài.
- [x] Dùng queue existing, CPU execution cho Corona, không khóa scheduler GPU vô ích; progress dựa log/state, hủy process tree thuộc job và cleanup workspace đã xác thực.
- [ ] Native integration: cùng scene render trực tiếp và qua app; không lệch effective material/scene settings. License errors fail rõ ràng, không fallback.
- [ ] Chạy host-dependent native smoke tests, review và commit task; mock tests không đủ để đánh dấu Corona native hoàn tất.

## Task 5: Preview trung thực và hiệu chuẩn Cycles

**Files:** modify `app/static/app.js`, `app/static/index.html`, `app/material_render_settings.py`, `app/static/studio/scene-presets.json`, `app/cycles_render_worker.py`; create `tests/test_render_engine_selection.py`; extend `tests/test_material_render_settings_flow.py`, `tools/render_quality_comparison.py`.

**Interfaces:** UI chọn engine đưa vào immutable job snapshot cho render final. Preview settled tiếp tục dùng WebGL/Cycles và được ghi nhãn là xem nhanh.

- [ ] Viết fail test đổi vật liệu khi preview cũ đang chạy không cho ảnh cũ ghi đè; kiểm tra preview/final cùng material map/UV/light/color snapshot theo giới hạn từng engine.
- [x] Implement lựa chọn engine final, preflight availability, không fallback và metadata provenance; preview tương tác vẫn là WebGL/Cycles. Không thay source texture bằng ảnh AI.
- [ ] Render ablation 21386: flat, height-only, normal-only, combined; giữ camera/lights/roughness/UV cố định. Chỉ thay một nhóm biến mỗi lần, ghi ảnh/manifest và nhận định.
- [ ] So sánh color management trên thẻ xám/ramp trước vật liệu; không gọi Standard của Blender là tương đương Corona chỉ theo tên. Chọn cấu hình từ phép đo, không sửa màu texture để bù.
- [ ] Thử thêm 21387 và 21006 khi có reference; chỉ thêm profile Cycles có version nếu tốt lên nhất quán, không thay preset cũ âm thầm. Cycles không đạt thì native vẫn là đường Corona reference.
- [ ] Chạy flow/UI tests và kiểm tra ảnh thật; review, commit task.

## Task 6: Nghiệm thu, portable và rollback

**Files:** create `tests/test_corona_parity_metrics.py`, `docs/render-quality/corona-reference-validation.md`; extend `tools/benchmark_corona_parity.py`, `tests/test_portable_material_studio.py`, `tools/package_material_studio_candidate.ps1`, `README.md`.

**Interfaces:** `compare_reference(reference_path: Path, candidate_path: Path, manifest_pair: tuple[dict, dict]) -> dict` trong benchmark tool; báo eligibility, pixel/ROI metrics và provenance, không chỉ một điểm tổng.

- [ ] Viết tests fixture synthetic: ảnh y hệt đạt, exposure shift fail, camera/crop mismatch không đủ điều kiện, ảnh nhiễu dùng repeat baseline; run `python -m unittest discover -s tests -p test_corona_parity_metrics.py -v`.
- [ ] Native gate: effective scene/material/map/display settings trùng; error ứng dụng-vs-direct không vượt noise baseline của render reference lặp quá 10% hoặc floor RMSE 1/255 trên ảnh display-normalized (lấy ngưỡng lớn hơn). Kiểm tra ROI cầu/tường/sàn; lưu cả ảnh raw khi có.
- [ ] Đánh giá trực quan 100%: màu, lobe highlight, grain scale, bump, contact shadow, UV seams. Metrics không thay được kiểm tra chi tiết hoặc chứng minh vật liệu đúng vật lý.
- [ ] Cycles báo sai khác riêng, không dùng gate native để tuyên bố pixel-equivalence. Final phải đạt native gate mới gắn nhãn đã kiểm chứng khớp reference.
- [ ] Source tests chạy với UPGRADE4K_TEST_ROOT trỏ đúng source; portable tests chạy lại trên bản đóng gói. Full Python unittest suite, Node tests và native end-to-end: import -> edit -> save -> reopen -> preview -> final -> cancel.
- [ ] Package không kèm runtime/license Corona/Max; preflight hiển thị phụ thuộc. Giữ bản portable cũ để rollback, không ghi đè dữ liệu người dùng.
- [ ] Viết báo cáo ảnh trước/sau, runtime/version, thời gian/CPU/RAM, test pass/fail/pending và giới hạn; review và commit release candidate.

## Thứ tự và điều kiện dừng

Task 1 -> Task 2 -> Task 3 -> Task 4 -> Task 5 -> Task 6. Thiếu scene/runtime không chặn unit tests và chuẩn hóa state, nhưng chặn nghiệm thu Corona. Không đổi engine mặc định hoặc công bố parity khi native test chưa chạy. Đây là kế hoạch nhiều giai đoạn, không phải vài chỉnh slider; ước lượng lịch sau smoke spike và có baseline.

## Nguồn kỹ thuật

- https://support.chaos.com/hc/en-us/articles/4528127562257-How-to-render-using-Corona-Standalone-3ds-Max — khác biệt host/Standalone.
- https://support.chaos.com/hc/en-us/articles/4665349542417-What-are-the-system-requirements-of-Corona — renderer Corona sử dụng CPU.
- https://support.chaos.com/hc/en-us/articles/4528320253329-Corona-Normal-Map-3ds-Max — normal interpretation và phối additional bump.

## Self-review

- [x] Bao phủ mục tiêu ảnh thật, đối chiếu Corona, đường native, map/UV/color và nghiệm thu.
- [x] Không suy diễn normal thừa hoặc mọi map cùng UV 5x5; giữ bằng chứng chưa đủ rõ ràng.
- [x] Review Focus được gắn test ở các task tương ứng.
- [x] Không coi mock tests, tên engine hoặc screenshot là bằng chứng native parity.
- [x] Giới hạn phụ thuộc scene/license được nêu; không hạ mục tiêu nếu thiếu runtime.
