# Material Studio Scene and Output Implementation Plan

> **Execution record:** Source and portable implementation are complete. The two presets pass an 8-render Cycles matrix at 1:1, 4:3, 16:9 and 9:16; camera fit is implemented for Cycles and the browser viewport, and explicit camera snapshots are preserved. The fresh browser screenshot check remains open because the automation tool could not identify the active Edge URL. Evidence is in `docs/rendering/material-studio-acceptance.md`.

**Goal:** Cảnh mặc định thống nhất, tên thư mục theo nguồn và footer gọn.

**Architecture:** Lưu provenance riêng khỏi đường dẫn map hiện tại; dùng một SceneSpec JSON cho các renderer; lập kế hoạch đường dẫn trước khi chạy job.

**Tech Stack:** Python, SQLite, Three.js, Cycles, CSS hiện có.

**Spec:** `2026-10-18-material-studio-next-plan.md`, Design brief.

## Global Constraints

Áp dụng toàn bộ Global Constraints trong kế hoạch tổng. Chỉ thực hiện sau khi duyệt; không sửa giá trị vật liệu khi đổi cảnh.

## Review Focus

Trùng mã giữa thư mục; tài liệu cũ thiếu nguồn; tên Windows/Unicode; frame cũ khi đổi cảnh; bố cục trên màn hình hẹp. Các test gắn với A1–A4 dưới đây.

## A1 — Lưu nguồn và định danh không trùng

**Files:** modify `app/material_exporter.py`, `app/material_repository.py`, `app/main.py`, `app/static/studio/material-persistence.js`, `app/static/app.js`; create `app/material_source.py`, `tests/test_material_source.py`; extend `tests/test_material_repository.py`.

**Interfaces:** `make_source_info(scan_root: Path, material_dir: Path, collection_id: str) -> dict`; trả `source={version:1, collection_id, root_name, relative_dir, display_code, origin_status}`. `relative_dir` là đường dẫn tương đối dạng POSIX, không chứa đường dẫn ổ đĩa. Collection ID được lưu trong repository, có thể rebind đường dẫn root khi chuyển máy. ID nội bộ kết hợp collection + relative_dir + display_code; UI/tên xuất dùng display_code/custom_name, không hiện ID nội bộ.

- [ ] Viết test: hai thư mục chứa mã 21386 tạo hai vật liệu; scan lại cùng collection không nhân đôi; hai collection cùng tên được giữ riêng; bump dùng chung không thành nhóm riêng.
- [ ] Viết test repository: document v1/v2 đọc được sau thêm schema v3; giữ zero, revisions, map paths và tên tùy chỉnh; đổi map không đổi source; rebind root giữ identity.
- [ ] Chạy `python -m unittest discover -s tests -p 'test_material_source.py' -v` bằng Python portable và root source; xác nhận test mới thất bại do thiếu hành vi.
- [ ] Thực hiện grouping theo directory + mã. Với map ở thư mục con vai trò chưa có quy tắc nhận diện rõ, không tự ghép xuyên cây; báo nhóm cần kiểm tra thay vì ghép nhầm.
- [ ] Migration giữ ID tài liệu cũ, bổ sung source khi có root đáng tin. Nếu không có, dùng `origin_status=unknown`, xuất dưới `Chua_xac_dinh_nguon`; hiển thị yêu cầu quét lại nguồn, không đoán từ map replacement/temp.
- [ ] Chạy test source + repository PASS, kiểm tra tên/selection UI không phụ thuộc ID cũ.

## A2 — Đường dẫn render đơn và batch

**Files:** create `app/material_output_paths.py`, `tests/test_material_output_paths.py`; modify `app/material_renderer.py`, `app/material_render_jobs.py`, `app/main.py`, `app/static/app.js`; extend `tests/test_material_render_jobs.py`, `tests/test_material_render_process.py`.

**Interfaces:** `plan_render_outputs(materials: list[dict], output_root: Path, existing_policy: str = 'keep') -> list[dict]`; mỗi entry có `material_id, relative_path, resolved_path, warnings`. Chỉ backend quyết định đường dẫn, snapshot lưu source + custom_name + output settings. Job ID vẫn nội bộ, không dùng làm tên thư mục người dùng.

- [ ] Test single/batch đều sinh `renders/<root_name>/<relative_dir>/<custom_name>.png`; hai vật liệu cùng thư mục không tạo thư mục phụ theo vật liệu.
- [ ] Test giữ nguyên tên Unicode hợp lệ; loại ký tự/tên Windows không hợp lệ có báo tên đã chuẩn hóa; chặn traversal, junction/symlink thoát output root và path quá dài.
- [ ] Test xung đột khác hoa/thường hoặc sau chuẩn hóa: không ghi đè; tên PNG không tự thêm hậu tố. Nếu xung đột, toàn lượt dùng `renders/Lan_002/<root>/<relative>/<name>.png`, tăng số lượt có đặt chỗ nguyên tử. Trong cùng lượt nếu hai vật liệu cùng đường dẫn sau chuẩn hóa, trả lỗi trước chạy và chỉ ra hai vật liệu cần đổi tên/nguồn. Hai collection có cùng root name được phân biệt bằng tên collection người dùng nhìn thấy; không tự gộp.
- [ ] Chạy test mới để xác nhận FAIL; triển khai planner + reservation và tích hợp mọi endpoint render, kể cả endpoint legacy. Tôn trọng thư mục xuất người dùng chọn.
- [ ] Giữ preview cache riêng, không tạo cây render người dùng cho preview. File final chỉ công bố sau ghi xong; download theo job/token, không mở route đọc file tùy ý ngoài output root.
- [ ] Chạy focused tests PASS; thử batch 3 vật liệu, hủy sau ảnh đầu và lỗi map ảnh thứ hai: ảnh đã xong giữ nguyên, báo lỗi theo item, progress không treo ở 100% giả.

## A3 — Cảnh Góc phòng và Studio dùng chung

**Files:** create `app/static/studio/scene-presets.json`, `app/material_scene_spec.py`, `tests/test_material_scene_spec.py`, `tests/material_scene_presets.test.js`; modify `app/cycles_render_worker.py`, `app/material_renderer.py`, `app/main.py`, `app/static/app.js`, `tools/material_pathtracer_entry.js`, `app/static/index.html`, `app/static/studio/material-persistence.js`.

**Interfaces:** `resolve_scene_spec(preset_id: str, aspect: float, overrides: dict | None) -> dict`; SceneSpec v1 có `preset_id, units, objects, camera, lights, environment, color_management`. Browser đọc cùng JSON; Cycles dùng adapter hệ trục rõ ràng. Chỉ chấp nhận preset whitelist và numeric overrides hợp lệ, không nhận object/asset path tùy ý từ client.

- [ ] Test fixture scene giữa JS/Python: cùng world transform, kích thước cầu, floor contact, camera target/FOV, ánh sáng và mapping sau chuyển hệ trục. Snapshot preview/final cùng scene hash khi chỉ khác sample/resolution.
- [ ] Tạo `wood_corner`: cầu nguyên, không vòng/bục; floor, wall, baseboard; sphere ở vùng dưới phải trong ảnh 1:1, đường tiếp xúc sàn/tường khoảng phần dưới ảnh; ánh sáng mềm phía trên phải. Dùng radius/world scale hiện có làm điểm xuất phát, bố cục chính xác được chốt bằng render tham chiếu.
- [ ] Tách UV orientation/scale của sphere, wall, floor; vân tường đứng, vân sàn chạy trên mặt phẳng. Tất cả dùng vật liệu đang chỉnh. Cho đổi preset/model độc lập: chọn Góc phòng mặc định sphere, vẫn có thể chọn model khác; Studio giữ shader ball/đế hiện tại.
- [ ] Lưu cảnh/camera dưới trạng thái workspace và freeze trong render job; batch dùng một scene snapshot, mỗi vật liệu dùng maps/params riêng. Phiên cũ thiếu scene_preset được giữ Studio, phiên mới mặc định Góc phòng.
- [ ] Giữ orbit/zoom và reset camera theo preset. Khi đổi tỉ lệ ảnh, giữ vật thể trong khung bằng vertical FOV + khoảng cách camera được tính theo bounding box; không scale méo hình học hoặc texture.
- [ ] Hủy/invalidate preview theo revision khi đổi cảnh; không hiện ảnh cảnh trước trong trạng thái đã hoàn tất của cảnh mới. Final/batch dùng đúng snapshot kể cả UI đổi trong lúc chạy.
- [ ] Render kiểm tra 1:1, 4:3, 16:9, 9:16 cho hai cảnh; so browser + Cycles, kiểm tra sphere không lơ lửng/cắt khung. Không cần khớp màu gỗ ảnh mẫu vì maps người dùng khác.

## A4 — Footer và controls

**Files:** modify `app/static/index.html`, `app/static/style.css`, `app/static/app.js`; extend `tests/test_portable_material_studio.py` nếu có kiểm tra layout tĩnh lỗi thời.

- [ ] Đặt hai nút width/flex-basis 230 px, min-height 42 px, gap 10 px; bỏ flex-grow của nút xuất. Giữ nhóm phải và vùng output folder trái.
- [ ] Thêm chọn cảnh ngắn gọn trong preview; hàng render options chỉ xuất hiện khi mở render như hiện tại. Không nhét thuật ngữ engine vào luồng thao tác không cần thiết.
- [ ] Kiểm tra trực quan ở 1920, 1500, 1280, 1024 px và zoom trình duyệt 125%/150%: hai nút cùng kích thước, chữ không bị cắt, xuống hàng khi thiếu chỗ, toolbar không tràn ngang. Không thêm unit test chỉ soi chuỗi CSS.

**Gate A:** ảnh/camera đúng giữa các renderer, nguồn/filename đúng cả single/batch, không mất dữ liệu cũ, footer gọn; gửi ảnh chụp và cây output thực tế để nghiệm thu.
