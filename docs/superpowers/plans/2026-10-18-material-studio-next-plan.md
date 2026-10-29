# Material Studio: Scene, Quality and Export Implementation Plan

> **Execution record:** The user approved implementation on 2026-10-18 and asked that work continue through completion. This plan records the completed local implementation and the remaining environment-specific acceptance checks.

**Goal:** Hoàn thiện cảnh render mặc định, đầu ra theo nguồn, preview rõ chi tiết và chuyển đổi vật liệu có kiểm chứng.

**Architecture:** Ba gói độc lập dùng chung tài liệu vật liệu và snapshot bất biến. Giữ Three.js cho tương tác, Cycles cho preview chính xác và ảnh cuối; thêm mô tả cảnh dùng chung và lớp chuyển đổi riêng cho mỗi phần mềm đích.

**Tech Stack:** Python/FastAPI/SQLite hiện có, Three.js/WebGLPathTracer, Blender portable 4.5.14/Cycles/OIDN, JavaScript/CSS; không mặc định nâng thư viện hoặc thêm runtime thương mại.

**Spec:** Design brief trong tài liệu này; ba kế hoạch con bên dưới là các phần triển khai của cùng yêu cầu.

**Status:** Người dùng đã duyệt triển khai ngày 2026-10-18. Đang thực hiện trong checkout hiện tại để giữ toàn bộ thay đổi source/portable chưa commit. Giữ giao diện v1.2 trừ khi người dùng yêu cầu đổi phiên bản.

## Design brief

- Cảnh mặc định giống bố cục tham chiếu: cầu nguyên trên sàn gỗ, lệch dưới phải, tường gỗ có chân tường, ánh sáng cửa sổ mềm bên phải. Giữ cảnh Studio hiện tại làm tùy chọn.
- Cùng lựa chọn cảnh cho preview tương tác, preview Cycles, render đơn và batch. Không dùng đổi cảnh để âm thầm chỉnh thông số vật liệu.
- Đầu ra bảo toàn tên và cây thư mục nguồn; tên PNG theo tên vật liệu người dùng đặt.
- Hai nút render hàng loạt và xuất thư viện bằng nhau, rộng 230 CSS px, cao tối thiểu 42 px, cách nhau 10 px, căn phải; cửa sổ nhỏ được xuống dòng.
- Cải thiện độ rõ chi tiết, bóng phản xạ và độ sạch ảnh mà vẫn giữ mọi khả năng chỉnh vật liệu.
- Chuyển đổi đầu ra theo ngữ nghĩa Corona Physical/Legacy + IOR; phân biệt chuyển trực tiếp, gần đúng, bake và chưa hỗ trợ. Không tuyên bố engine khác giống Corona từng pixel.

## Global Constraints

- Windows portable, GPU tối thiểu 6 GB VRAM; không yêu cầu cài 3ds Max/Corona để dùng Studio.
- Xử lý vật liệu được ưu tiên; không chạy upscale đồng thời. Một tác vụ Cycles GPU tại một thời điểm; nhường GPU khi final/batch bắt đầu.
- Giữ Level/Rough/Bump 0–1 trên preview, IOR 0–3; ô nhập chi tiết giữ giá trị người dùng. Giá trị ngoài miền backend hỗ trợ phải báo rõ, không tự sửa dữ liệu gốc.
- Texture scale 1.0–3.0, bước 0.1; 2x = vân lớn gấp đôi, repeat = 1 / scale. Phân biệt hệ số tương đối với kích thước vật lý của texture.
- Giữ map màu, bump/height, normal và noise riêng; Noise có thể chọn Refraction Amount, Roughness, IOR, Displacement, Opacity hoặc không nối.
- Không suy roughness từ ảnh màu; không tự giảm bump hay dùng AI upscale để làm đẹp ảnh đánh giá vật liệu.
- Giữ tiến trình 0–100%, hủy, kết quả batch đã hoàn tất và cơ chế chống hiển thị preview cũ.
- Dữ liệu cũ phải mở được; không reset vật liệu hoặc ghi đè output cũ âm thầm. Không đưa đường dẫn nguồn máy người dùng vào gói chia sẻ.
- Chỉ thay file runtime được liệt kê khi cập nhật portable; không ghi đè data, outputs, map hay cấu hình người dùng.

## Lựa chọn kiến trúc

1. **Khuyến nghị:** giữ engine hiện có, thống nhất mô tả cảnh và vật liệu, cải thiện preview Cycles khi dừng thao tác, thêm adapter xuất. Giữ lợi ích của bản đang chạy và có thể nghiệm thu từng phần.
2. Chuyển toàn bộ sang worker Cycles sống lâu: có thể giảm thời gian khởi động nhưng thêm rủi ro hủy, cache và VRAM; chỉ cân nhắc sau đo latency.
3. Thay engine hoặc tích hợp renderer thương mại: phạm vi lớn, thêm vấn đề runtime/license/portable; không nằm trong đợt này.

## Review Focus

1. Hai nguồn có cùng mã/tên thư mục phải giữ vật liệu tách biệt và không ghi đè ảnh — gói A, nhiệm vụ A1/A2.
2. Vật liệu cũ thiếu thông tin nguồn hoặc người dùng đổi map không được mất tên/thiết lập — A1.
3. Camera thay đổi liên tục, đổi cảnh, hủy batch không được hiện frame cũ hoặc giữ GPU — A3/B2.
4. Vân mảnh, highlight và bóng tối phải được kiểm tra riêng, tránh điểm ảnh toàn khung che mất lỗi — B1/B3.
5. Export có cổng hoặc phiên bản không hỗ trợ phải báo theo vật liệu/thông số, không im lặng báo thành công — C1–C4.

## Thứ tự và bàn giao

| Thứ tự | Kế hoạch | Kết quả có thể nghiệm thu |
|---|---|---|
| 1 | [A — Cảnh, nguồn và giao diện](2026-10-18-material-studio-scene-output-plan.md) | Cảnh mới trên mọi đường render; đúng thư mục; nút gọn |
| 2 | [B — Chất lượng và preview](2026-10-18-material-studio-quality-plan.md) | Bộ ảnh đối chiếu, preview theo kích thước thật, kết quả đo 6 GB |
| 3 | [C — Chuyển đổi vật liệu](2026-10-18-material-studio-export-plan.md) | Adapter, gói xuất, báo cáo mức hỗ trợ, kiểm chứng host khi có |
| 4 | Tích hợp và portable | Bản chạy thử cùng bộ kết quả nghiệm thu |

Không làm lại các cải tiến đã có: OIDN High/Accurate/Albedo+Normal, AgX, preview Cycles sau idle, PNG lossless và progress. Xác minh chúng đang chạy đúng trước khi thay.

## Nghiệm thu tích hợp và portable

- [x] Ghi nhận checkout đang chứa thay đổi Studio/portable đã có; giữ nguyên chúng, không tạo commit trộn các thay đổi cũ.
- [x] Dùng `UPGRADE4K_TEST_ROOT` để chạy cùng suite trên source, portable và ZIP giải nén; xác nhận portable acceptance import từ đúng root.
- [x] Chạy toàn bộ Python suite: 90/90 trên source, portable folder và extracted ZIP.
- [x] Chạy Node 5 tests và `node --check app/static/app.js`, `material-camera-framing.js` trên source và extracted ZIP.
- [x] Build lại path-tracer bundle, giữ license, đồng bộ allowlist runtime và đối chiếu SHA-256.
- [x] Xác minh GPU render preview cân bằng 1920×1080/256 spp, render extracted portable 512×512/64 spp và ma trận camera Cycles 8/8 cho hai cảnh ở 1:1, 4:3, 16:9, 9:16; test batch, cancel, progress và output paths.
- [x] Đóng gói allowlist v1.2, loại `data`, `inputs`, `outputs`, `sample`, `temp` và public tunnel; kiểm tra inventory và giải nén ZIP sang `temp/U4K12X`.
- [x] Khởi chạy app từ ZIP đã giải nén trên localhost; HTTP 200 và badge v1.2.
- [x] Cập nhật acceptance report, tách rõ trạng thái code và các cổng cần host/GPU khác.

Browser screenshot check for the new aspect-aware viewport camera remains open: the browser automation tool could not reliably identify the active Edge URL. Cycles renders and camera unit tests passed; do not treat them as a visual browser acceptance.

## Quyết định đã áp dụng

- Đã chọn kiến trúc 1 và thực hiện A → B → C → portable.
- Cảnh Góc phòng là mặc định cho phiên mới; phiên cũ được giữ camera/cảnh đã lưu để tránh mất bố cục.
- Mặc định giữ file cũ; khi trùng đường dẫn tạo đợt `Lan_002`, giữ nguyên cây nguồn và tên PNG bên trong.
- D5 không được gọi là xuất native khi chỉ có map + JSON. Phần chuẩn bị/bake và báo cáo đã được hoàn thiện trong Studio; kiểm chứng host native là cổng nghiệm thu riêng vì ứng dụng đích chưa có trên máy phát triển.
- Giữ ZIP portable cũ; tạo candidate v1.2 riêng theo allowlist, loại dữ liệu người dùng và launcher tunnel chưa có xác thực.

## Cổng nghiệm thu ngoài môi trường phát triển

- Nhập/render bằng các phiên bản 3ds Max/Corona, V-Ray, SketchUp và D5 cụ thể chưa thể chạy ở đây.
- Mục tiêu 80–90% realtime cần ảnh cùng map, camera, ánh sáng và tone mapping; chưa được khẳng định từ ảnh khác vật liệu.
- Candidate đã chạy trên RTX 3050 6 GB; GPU/driver thứ hai và máy Windows sạch vẫn cần nghiệm thu riêng.
