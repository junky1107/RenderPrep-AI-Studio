# Material Studio Cross-renderer Export Implementation Plan

> **Execution record:** Approved and implemented on 2026-10-18. Adapter behavior and the limits of unverified host formats are documented in `docs/rendering/material-conversion-matrix.md` and `docs/rendering/material-studio-acceptance.md`.

**Goal:** Chuyển đổi tham số có ngữ nghĩa rõ, không bỏ sót âm thầm và có bằng chứng mức tương thích.

**Architecture:** Material document là dữ liệu gốc; adapter từng target sinh material graph + assets + report. Bake chỉ cho thành phần mà workflow đích biểu diễn được; không sửa document hoặc giả làm native material khi chưa có định dạng/API được xác minh.

**Tech Stack:** Python, MAXScript, Ruby, XML serializer, PNG data maps; kiểm chứng bằng ứng dụng đích hợp lệ khi có. Runtime Studio không phụ thuộc 3ds Max/Corona/V-Ray/D5 được cài trên máy người dùng.

**Spec:** `2026-10-18-material-studio-next-plan.md`.

## Global Constraints

Áp dụng constraints kế hoạch tổng. IOR là IOR, không đưa Disney slider vào UI. Chuyển đổi Physical/Legacy tách biệt; không có hệ số duy nhất đảm bảo cùng hình ảnh trên mọi engine.

## Review Focus

Level bị bỏ qua; roughness/glossiness đảo hai lần; data-map gamma/normal Y khác; noise sai cổng hoặc mất scalar; native API không có nhưng script im lặng — C1–C4.

## C1 — Hợp đồng tham số và báo cáo

**Files:** create `app/material_conversion.py`, `tests/test_material_conversion.py`, `docs/rendering/material-conversion-matrix.md`; modify `app/material_exporter.py`, `app/static/app.js`.

**Interface:** `convert_material(material: dict, target: str, target_profile: str) -> dict`; trả `material_name, target, profile, graph, textures, parameter_results, warnings`. Mỗi parameter result có `source_value, target_value, method, reason, verification`; method = direct/approximate/baked/unsupported, verification = generated/import-tested/render-tested. Các mức này độc lập: direct vẫn có thể chưa import-tested.

- [ ] Lập matrix cho cả Physical và Legacy: Level, roughness, bump height, normal, IOR, texture scale, metalness, thin shell, anisotropy/rotation, translucency, refraction amount, caustics, dispersion, clearcoat/roughness/IOR, opacity và sáu noise targets.
- [ ] Mô tả chính xác map thay thế hay nhân scalar cho từng cổng và từng model; đối chiếu exporter Corona + renderer hiện tại, không coi tên giống nhau là semantics giống nhau. Ghi rõ current Cycles displacement là bump-only.
- [ ] Test mọi tham số đều có result, kể cả không hỗ trợ; giữ số 0; NaN/Infinity bị từ chối; IOR ngoài miền đích được báo, không silently clamp document.
- [ ] Test roughness mode và glossiness fallback chỉ invert một lần, cả scalar và map; UV repeat đúng 0.5 ở scale2; color linear/data map được phân biệt.
- [ ] Chạy test FAIL, viết conversion schema + adapters skeleton chỉ trả unsupported khi chưa implement; PASS khi không tham số nào bị rơi. UI và report JSON/HTML nêu rõ mức hỗ trợ theo từng vật liệu.
- [ ] Thêm `texture_size_mm` tùy chọn (width,height) để chuyển UV vật lý khi biết. Dữ liệu cũ chưa có dùng quy ước 1200x2400 mm hiện tại nhưng phải ghi approximate, không gọi đó là kích thước thật của map.

## C2 — Corona và V-Ray 3ds Max

**Files:** modify `app/material_exporter.py`; extend `app/material_conversion.py`, `tests/test_material_exports.py`, `tests/test_material_conversion.py`; create `tools/host_validation/material_roundtrip.ms`.

- [ ] Test xuất Level, roughness, IOR, refraction/opacity và advanced fields có hỗ trợ; bump/normal kết hợp đúng graph; noise cổng nào không có phải báo rõ theo property và phiên bản, không tự chuyển sang roughness.
- [ ] Thực hiện adapter Physical/Legacy → VRayMtl: đối chiếu property của phiên bản host, Fresnel IOR và cách dùng roughness. Không suy tên property của MAXScript từ tài liệu App SDK vì API khác nhau.
- [ ] Loại `bump * 30` khỏi vai trò công thức đã chứng nhận. Lưu profile đơn vị, world scale và strength; hiệu chuẩn bằng plane/sphere cùng kích thước, map gradient/sinusoid và normal chuẩn. Nếu chưa render được host, gắn approximate/uncalibrated và giữ dữ liệu gốc trong report.
- [ ] Áp gamma/data color space đúng cho bump, normal, scalar noise; kết hợp height + normal qua node native. Đối chiếu normal Y convention bằng fixture có hướng, không tự flip mọi map.
- [ ] Script có capability probes và log từng assignment thất bại. Material thiếu plugin/essential property không được báo hoàn thành đầy đủ. Đường dẫn/tên được escape đúng ngôn ngữ, không interpolate chuỗi thô.
- [ ] Host harness tạo thư viện, đọc lại thông số/property, reopen và render fixture, ghi phiên bản engine. Generated-script unit test không thay cho import/render test. Không có host thì bàn giao harness/package và ghi chưa kiểm chứng, không chặn Studio render.

## C3 — V-Ray SketchUp

**Files:** modify `app/material_exporter.py`, `app/material_conversion.py`, `tests/test_material_exports.py`; create `tools/host_validation/sketchup_import_check.rb` và thư mục fixture định dạng đã xác minh khi có nguồn hợp lệ.

- [ ] Giữ Ruby nạp SketchUp cơ bản như fallback, dùng custom_name đúng như UI; không gọi fallback là vật liệu V-Ray hoàn chỉnh.
- [ ] Xác minh đường nhập `.vrmat` và schema từ tài liệu chính thức + file nhỏ do V-Ray hợp lệ xuất. Chưa có schema/reference hợp lệ thì giữ trạng thái experimental; không đoán XML bằng tên property MAXScript.
- [ ] Sau xác minh, serializer dựng graph base/level, roughness, Fresnel IOR, bump/normal, refraction/opacity, UV và noise theo matrix C1. Mọi texture path tương đối trong gói, không phụ thuộc thư mục máy phát triển.
- [ ] Test parse XML, graph references, relative assets, Unicode/escape; host import test phải tìm được maps sau chuyển folder, đọc lại tên/thông số và render fixture trước khi nâng trạng thái import-tested/render-tested.
- [ ] Ghi phiên bản SketchUp/V-Ray đã thử; khác phiên bản không tự được coi là đã tương thích.

## C4 — D5: chuẩn bị vật liệu PBR và giới hạn native

**Files:** create `app/material_baking.py`, `tests/test_material_baking.py`; modify `app/material_exporter.py`, `app/material_conversion.py`, `tests/test_material_exports.py`.

**Interface:** `bake_material_maps(material: dict, target_profile: dict, destination: Path) -> dict`; trả map paths + baked_operations + unresolved_parameters. Baked assets dùng tên riêng, không ghi đè maps gốc.

- [ ] Test bake Level vào base color trong linear rồi mã hóa sRGB; roughness scalar + map đúng semantics từ C1; opacity tương tự. Không bake lighting/AO giả vào base color.
- [ ] Test phối hợp height/normal theo UV metric và normal convention đã xác minh. Nếu thiếu kích thước vật lý, xuất approximate + metadata; không gọi việc copy bump thành `_normal` là chuyển đổi.
- [ ] Đóng gói PBR map theo suffix D5, manifest + hướng dẫn ngắn + báo cáo missing controls. Bake chỉ có hiệu lực theo import profile có scalar trung tính đã thử; không hứa một-click giống hoàn toàn nếu D5 còn nhân slider/default khác.
- [ ] Với IOR, không sao chép số IOR vào Specular. Chỉ thiết lập quy đổi khi có công thức/đường cong của D5 đã xác minh; nếu không, ghi manual/unsupported. Refraction, dispersion, caustics, thin shell và coat không thể được giả lập đầy đủ bằng một bộ ảnh PBR chung.
- [ ] Nghiên cứu đường native/bridge chính thức tương thích portable và license. Chỉ triển khai nếu có API/định dạng hợp lệ, khả năng đặt tham số và bằng chứng import; không reverse-engineer/đổi đuôi JSON thành `.d5mat`. Không có đường hợp lệ thì sản phẩm giao là PBR bake + báo cáo trung thực.
- [ ] Thử import thư mục thật trong D5 nếu có môi trường; kiểm tra không tự sinh normal thay cho normal đã chuẩn bị, tên/UV và hình ảnh. Chỉ nâng trạng thái sau khi có bằng chứng.

## C5 — Ma trận nghiệm thu và trải nghiệm xuất

**Files:** update `docs/rendering/material-conversion-matrix.md`, `docs/rendering/material-studio-acceptance.md`; modify export-result UI trong `app/static/app.js`.

- [ ] Chạy unit suite cho conversion/export/baking trên source và portable; test thêm tên có dấu, ký tự script, texture mất, tên asset trùng trong các thư mục khác nhau.
- [ ] Test gói zip sau giải nén ở đường dẫn có dấu/khoảng trắng; mỗi vật liệu có assets riêng hoặc tên asset không va chạm, references đầy đủ.
- [ ] Xuất kèm report: đầy đủ / chuyển gần đúng / cần chỉnh tay / chưa hỗ trợ, phiên bản đã thử. Một cảnh báo áp dụng nhiều vật liệu được tóm tắt, có chi tiết khi mở; không bắt xác nhận lặp lại khi người dùng đã chọn xuất.
- [ ] So reference với cùng mesh/world scale/maps/camera/light/exposure ở engine đích; khác BRDF vẫn có thể cần hiệu chuẩn. Không dùng màu ảnh khác lighting để kết luận công thức sai.
- [ ] Release gate chia hai phần: chức năng Studio + package generator có thể nghiệm thu cục bộ; tương thích native chỉ nghiệm thu khi host chạy thật. Không cài hoặc yêu cầu người dùng mua renderer chỉ để dùng Studio.

## Tài liệu kỹ thuật dùng làm điểm xuất phát

- [D5 PBR import](https://docs.d5render.com/user-guide/material/what-are-the-material-tools-what-are-they-used-for): naming/workflow, không phải bằng chứng scalar auto-import.
- [D5 material settings](https://docs.d5render.com/getting-started/d5-workflow/material): UV stretch và controls.
- [V-Ray SDK material](https://docs.chaos.com/display/APPSDK/V-Ray%2BMaterial): semantics BRDF; kiểm tra riêng MAXScript/Ruby/VRmat host API.
- [Blender sampling](https://docs.blender.org/manual/en/4.2/render/cycles/render_settings/sampling.html): denoise/sampling; mọi property phải xác minh trong bundled 4.5.14 khi triển khai.
