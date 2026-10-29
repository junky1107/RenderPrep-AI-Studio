# Corona Material Parity — Implementation Plan đề xuất

> **Được thay thế về phạm vi triển khai bởi [Final Render Quality & Controls](2026-10-21-final-render-quality-controls.md).** Người dùng yêu cầu cải thiện ảnh render cuối và cho phép tự chọn lighting/UV/tone mapping kèm controls. Phần mô tả follow-up là yêu cầu sửa viewport bên dưới đã diễn giải sai trọng tâm; giữ tài liệu này chỉ làm lịch sử khảo sát. Thay đổi preview đã làm không đồng nghĩa đã sửa chất lượng final.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement the remaining parity work task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Follow-up implementation enables automatic Cycles refinement in the viewport.

**Goal:** Giảm sai lệch màu, phản xạ, bump và tỷ lệ vân giữa phần mềm và mẫu Corona bằng đầu vào, cảnh và phép đo có thể tái lập.

**Architecture:** Dùng snapshot Cycles preview hiện có sau khi viewport dừng tương tác; WebGL Raster tiếp tục phục vụ lúc xoay/chỉnh. Engine label bám theo ảnh thực tế đang hiển thị. Chỉ hiệu chuẩn thông số Corona sau khi có scene tham chiếu cùng hình học và ánh sáng.

**Tech Stack:** Python, Blender/Cycles, Three.js, three-gpu-pathtracer, JSON, unittest và Node tests hiện có.

**Spec:** Người dùng yêu cầu ngày 2026-10-21 so sánh ảnh Corona/app, kiểm tra `sample/21006`, đề xuất cải thiện; sau đó cung cấp output Cycles final và yêu cầu sửa để viewport thể hiện kết quả đúng hơn. Phạm vi sửa đầu tiên là dùng lại Cycles preview sau khi người dùng dừng tương tác.

## Bằng chứng và giới hạn

- Ảnh Corona: CoronaPhysicalMtl, Non-metal, Level 1.0, Roughness 0.4, IOR 1.52, Bump 0.5; thấy nối Base Color và Base Bump. Không thấy đủ toàn bộ material/bitmap/VFB để khẳng định mọi giá trị khác.
- Ảnh giao diện ứng dụng: vật liệu 21386, bump dùng chung Bump EV.jpg, bump khoảng 0.51; trạng thái dưới viewport là Preview (WebGL Raster). Nhãn Cycles GPU trên nút không chứng minh viewport đang hiển thị Cycles. Chưa xác định backend/version tạo ảnh quả cầu độc lập.
- Folder 21006 có `21006-bitmap-fullresolution.jpg` (6750 × 12000) và `Bump-NWG.jpg`; không có scene Corona, cấu hình ánh sáng, camera, VFB hay roughness map. Bump quan sát được là texture xám có vân riêng, không đủ cơ sở kết luận trùng với map trong screenshot.
- Ảnh KES: gỗ nâu tối, vùng tối sâu, highlight tập trung, chi tiết bump kín đáo. Ảnh cầu ứng dụng: màu nhạt hơn, highlight rộng, bề mặt sần rõ, vân lớn hơn. Khác hình học và framing nên không dùng pixel-diff toàn ảnh làm chỉ số vật liệu.
- `app/static/studio/scene-presets.json`: wood_corner có key_power=2200, key_size=12, world_strength=0.65, sphere.radius=0.48. Nguồn sáng lớn hơn nhiều vật mẫu là ứng viên giải thích highlight rộng; mức đóng góp phải đo bằng A/B, không khẳng định đây là nguyên nhân duy nhất.
- `app/cycles_render_worker.py:153–158`: height nhân bump_amount, Bump Distance cố định 0.0008; browser và GPU path tracer cũng dùng bump × 0.0008. Đây là quy ước của app, không phải hệ số tương đương Corona đã xác nhận.
- `app/static/app.js:3198–3224`: raster ACES, exposure 1.05/1.0; nhánh quality còn đặt envMapIntensity 1.45/1.15 và ambient 0.40/0.32. `tools/material_pathtracer_entry.js` dùng AgX; Cycles dùng AgX + Medium High Contrast. Tên AgX giống nhau chưa bảo đảm cùng display transform/look.
- `app/static/app.js:4780` đặt base texture sRGB; Cycles đặt data maps Non-Color. Chưa có bằng chứng đủ để kết luận lỗi double gamma.
- Sai lệch contract có bằng chứng tĩnh: browser dùng tiling_u/v và rotation; render request ở `app/material_renderer.py:394–432` chỉ truyền texture_scale; Cycles chỉ áp repeat và rotation sàn cố định. Vì vậy các UV control này chưa được chuyển đầy đủ sang final. Chưa biết ảnh mẫu có sử dụng control khác mặc định hay không.
- Chưa chạy render đối chứng và chưa có Corona scene. Kết luận trên là kiểm tra ảnh và mã nguồn hiện tại, không phải xác nhận runtime của bản ứng dụng đã chụp.
- Follow-up cung cấp `Upgrade4K_Portable/outputs/material_renders/sample/21006/21006-render-3dsmax.png` (2048 × 2048), một output cuối từ đường render Cycles của app. Ảnh giao diện trước đó ghi `Preview (WebGL Raster)`. `app.js` đã có auto-refine Cycles sau khi dừng chỉnh, nhưng `queueAccurateMaterialPreview` chặn tính năng này khi GPU path tracing chưa bật. Đây là khác biệt có thể sửa trực tiếp mà không đổi roughness, bump hoặc ánh sáng.

## Global Constraints

- Không sửa texture gốc để bù lỗi ánh sáng, không mặc định giảm Level cho toàn thư viện.
- Giữ Level=1, Roughness=0.4, IOR=1.52, Bump=0.5 cho ca tham chiếu ban đầu; không thêm normal/roughness map ngoài đầu vào đã xác nhận.
- Profile mới có ID/version riêng; dữ liệu cũ giữ hành vi cũ. Không cam kết pixel-identical giữa các engine.
- Metadata được lưu cục bộ, không tự upload texture hoặc scene; tiếp tục kiểm tra đường dẫn, enum, số hữu hạn và giới hạn hiện có.
- Không tăng samples/resolution như một cách sửa sai lệch màu và ánh sáng có hệ thống.

## Review Focus

1. Bump riêng và bump dùng chung phải chọn cùng một nguồn ở mọi backend.
2. UV rotation/tiling phải tồn tại qua lưu/mở và render final, kể cả sàn có rotation bổ sung.
3. Material/preset cũ không bị đổi hình âm thầm khi bổ sung profile.
4. Preview downsample không được bị coi là cùng chất lượng chi tiết với texture final.
5. Đường dẫn không hợp lệ, số NaN/Infinity, profile lạ phải bị chặn trước khi khởi tạo render.

## Phương án

- Chỉ chỉnh exposure/bump preset: nhanh nhưng dễ khớp riêng ảnh 21006 và sai các vật liệu khác; không chọn làm giải pháp chính.
- **Khuyến nghị: hiệu chuẩn Cycles + hợp nhất contract**, sau đó thêm preset hình ảnh gần KES. Có thể giữ tốc độ tương tác và đo được mức sai khác.
- Nếu bắt buộc đúng kết quả Corona: bổ sung quy trình render native trong 3ds Max/Corona trên máy có license. Đây là nhánh riêng, cần môi trường và scene thực tế; không nằm trong thay đổi hiện tại.

## Task 1: Khóa đầu vào và dựng baseline có thể tái lập

**Files:** tạo `tools/benchmark_corona_parity.py`, `tests/fixtures/corona_parity/21006.json`, `tests/test_corona_parity.py`; tái sử dụng `tools/benchmark_material_quality.py` và `app/material_renderer.py`.

**Interfaces:** `build_parity_manifest(material: dict, scene: dict, engine: str) -> dict`; kết quả gồm schema_version, map role/kind/hash/dimensions, effective params, scene hash, backend/version, quality và color pipeline. Không đưa đường dẫn máy cá nhân vào fixture được commit.

- [ ] Viết test manifest chọn bump riêng trước shared bump; không có normal input thì không tự sinh normal; thay file/hash hoặc engine thì manifest thay đổi.
- [ ] Chạy `python -m unittest discover -s tests -p test_corona_parity.py -v`, xác nhận test chưa có implementation thất bại; triển khai manifest và chạy lại đến PASS.
- [ ] Xác nhận 21006 là ca cần khớp; lấy cùng map của lần render Corona. Thu thập scene Max hoặc thông số camera, object/UVW/units, đèn/HDRI, bitmap gamma/blur, phiên bản Corona, VFB stack và ảnh trước tone mapping nếu có.
- [ ] Render baseline của app với snapshot cố định; xuất PNG và metadata. Nếu chưa có Corona scene, ghi rõ reference screenshot chỉ dùng đối chiếu định tính.
- [ ] Review và commit riêng task khi triển khai; không commit ảnh/texture người dùng vào repo nếu chưa cần thiết.

## Task 2: Đồng nhất UV và snapshot giữa preview/final

**Files:** sửa `app/material_renderer.py`, `app/cycles_render_worker.py`, `app/static/app.js`, `tools/material_pathtracer_entry.js`; thêm `tests/test_material_uv_contract.py`, `tests/material_uv_contract.test.js`.

**Interfaces:** snapshot giữ `texture_scale`, thêm `tiling_u`, `tiling_v`, `rotation` (độ); mặc định 1,1,0. `resolve_uv_transform(params: dict, surface: str, scene: dict) -> dict` trong module mới `app/material_uv.py`; trả repeat_u/v, rotation_radians, pivot=[0.5,0.5]. JS có hàm tương đương trong `app/static/studio/material-uv.js` và fixture dùng chung.

- [ ] Viết test scale=2, tiling=(2,3), rotation=90 cho sphere ra repeat=(1,1.5), rotation=pi/2; floor nhân room_repeat và thêm pi/2. Kiểm tra pivot giống nhau và persistence giữ các trường.
- [ ] Test default cũ không đổi; NaN/Infinity bị từ chối, giới hạn tiling 0.1–12 theo UI; rotation chuẩn hóa modulo 360.
- [ ] Chạy Python unittest và `node --test tests/material_uv_contract.test.js` trước/sau implementation; kiểm tra thực tế bằng checker có mũi tên bất đối xứng trên sphere, wall, floor ở cả ba backend.
- [ ] Review và commit task.

## Task 3: Tạo cảnh hiệu chuẩn và color pipeline có phiên bản

**Files:** sửa `app/static/studio/scene-presets.json`, `app/material_scene_spec.py`, `app/cycles_render_worker.py`, `tools/material_pathtracer_entry.js`, `app/static/app.js`; bổ sung `tests/test_material_scene_spec.py`, `tests/test_corona_parity.py`.

**Interfaces:** preset mới `corona_calibration_v1`; metadata công bố view_transform/look/exposure/output_space thực tế theo backend. Cycles preview/final dùng cùng snapshot; raster có nhãn xem nhanh và không được ghi nhãn đã khớp Corona.

- [ ] Test thêm preset không đổi hash/nội dung preset cũ; camera/material/lighting/color snapshot preview và final bằng nhau khi không có override; reject profile lạ và exposure không hữu hạn.
- [ ] Dựng cảnh kiểm chuẩn đơn giản cùng scale: mặt phẳng, cầu, thẻ xám; một area light và environment có tham số tách riêng. Giữ nguyên vật liệu khi thử ánh sáng.
- [ ] Render A/B riêng từng biến: world strength, kích thước key, power, exposure/look. Giá trị cuối lấy từ scene Corona hoặc phép đo đối chứng; không chọn một hệ số tối màu toàn cục từ screenshot.
- [ ] Kiểm tra color map decode đúng một lần, data map giữ dữ liệu; dùng thẻ xám và ramp để kiểm tra, không suy gamma từ độ sáng quả cầu.
- [ ] Chạy test scene và ca render baseline. Nếu chưa có scene Corona, chỉ chấp nhận đồng nhất nội bộ, không đánh dấu đã hiệu chuẩn Corona.
- [ ] Review và commit task.

## Task 4: Hiệu chuẩn bump và phản xạ sau khi khóa cảnh

**Files:** sửa `app/cycles_render_worker.py`, `app/static/app.js`, `tools/material_pathtracer_entry.js`, `app/material_conversion.py`; thêm `app/material_calibration.py`, `tests/test_material_calibration.py`; mở rộng fixture parity.

**Interfaces:** `resolve_bump_distance(profile_id: str) -> float`; profile `legacy_v1` trả 0.0008 để giữ hành vi cũ. Profile Corona mới chỉ thêm sau phép đo; bump amount và distance/scene units được ghi riêng vào metadata.

- [ ] Test giữ nguyên legacy 0.0008, bump=0 không làm lệch normal, không tự cộng normal khi chỉ có height map; reject profile lạ.
- [ ] Khóa cảnh/UV/color; render bump=0,0.25,0.5,1 tại cùng distance. So sánh độ nổi và breakup của highlight ở ảnh gần/xa, rồi mới hiệu chuẩn distance.
- [ ] Với bump=0, so roughness=0.2,0.4,0.6 ở IOR=1.52; không áp công thức đảo glossiness khi input đang là Physical Roughness.
- [ ] Kiểm tra bitmap type và blur của Corona. Roughness modulation phụ thuộc loại bitmap/phiên bản, không mặc định coi có trong ảnh node ghi Bitmap.
- [ ] Lưu báo cáo thông số, mức sai khác và giới hạn; render lại mẫu sáng/tối độc lập để tránh chỉ khớp 21006; chạy `python -m unittest discover -s tests -p test_material_calibration.py -v`.
- [ ] Review và commit task.

## Task 5: Preset gần bố cục KES và nghiệm thu

**Files:** sửa scene presets, `app/material_scene_spec.py`, `app/cycles_render_worker.py`, `app/static/app.js`, `tools/material_pathtracer_entry.js`; mở rộng benchmark parity; bổ sung `docs/rendering/corona-parity-acceptance.md`.

**Interfaces:** preset mới `wood_corner_reference_v1` tách biệt preset hiệu chuẩn; cùng camera/framing, UV, geometry và lighting ở các backend. Nếu chưa có model KES, dùng shader ball chung để kiểm vật liệu, không coi cầu trơn là đối chứng hình học tương đương.

- [ ] Test lựa chọn preset tồn tại qua lưu/mở và render; snapshot gồm backend/version, map hashes và profile version; fallback phải hiện rõ engine thực tế.
- [ ] Sau khi vật liệu đạt baseline, điều chỉnh framing, kích thước đối tượng, hướng vân và ánh sáng gần ảnh KES; geometry KES chính xác cần model nguồn.
- [ ] Chạy regression tests liên quan cùng benchmark ảnh. So ROI đã căn chỉnh: thẻ xám, vùng diffuse, highlight và vùng bump; không tính sai số toàn ảnh khi khác camera/mesh.
- [ ] Ngưỡng nghiệm thu đề xuất cho scene đã khớp: sai lệch luminance thẻ xám <=5%, median DeltaE00 vùng diffuse <=3, diện tích highlight theo mask cố định lệch <=10%; kiểm tra hai độ phân giải và một gỗ sáng/một gỗ tối ngoài 21006. Đây là mục tiêu đề xuất, chưa phải kết quả hoặc cam kết đạt.
- [ ] Riêng Cycles preview/final: cùng material/scene/color metadata, chênh lệch còn lại được giải thích bằng resolution/samples/denoise; lưu ảnh có/không denoise để nhận biết chi tiết bị mất.
- [ ] Review và commit task; tổng kết rõ đã khớp phần nào và còn giới hạn nào.

## Thứ tự ưu tiên và điều kiện kết thúc

Thực hiện 1 → 2 → 3 → 4 → 5. Có thể sửa contract và dựng phép đo khi chưa có scene Max; không thể xác nhận parity Corona chính xác chỉ từ screenshot. Hoàn thành khi có bộ đối chứng tái lập, báo cáo đo, ảnh trước/sau, không regression preset cũ và giao diện thể hiện đúng backend.

## Tài liệu tham khảo

- Chaos, mapping Physical Material: https://support.chaos.com/hc/en-us/articles/24223711659921-How-to-use-different-maps-with-Corona-Physical-Material
- Chaos, bump/normal filtering và giới hạn chỉ áp dụng Corona Bitmap: https://support.chaos.com/hc/en-us/articles/19161682524305-New-Bump-Normal-Filtering-in-Corona
