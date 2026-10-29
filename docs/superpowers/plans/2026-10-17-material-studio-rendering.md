# Studio vật liệu: realtime path tracing, render GPU và scale vân

> For agentic workers: khi tiếp tục roadmap, dùng superpowers:executing-plans theo từng task; chỉ dùng subagent-driven-development nếu người dùng chọn phương án đó. Người dùng đã duyệt triển khai MVP sau khi đọc kế hoạch ban đầu.

**Goal:** Xem vật liệu đáng tin cậy khi chỉnh sửa, render ảnh bằng GPU ngay trong ứng dụng, lưu scale vân riêng từng vật liệu và truyền đúng sang phần mềm đích.

**Target architecture:** Một MaterialDocument và SceneSnapshot dùng chung; frontend cung cấp raster preview và progressive path tracing; backend FastAPI điều phối Blender/Cycles trong tiến trình riêng để xuất ảnh. Exporter đọc cùng dữ liệu chuẩn, có bảng khả năng và kiểm thử theo từng phần mềm.

**Roadmap Tech Stack:** Three.js ESM + Vite/TypeScript cho module Studio, three-gpu-pathtracer + three-mesh-bvh với phiên bản khóa sau thử nghiệm, HDR/EXR, Blender LTS + Cycles/OptiX, FastAPI/Pydantic, SQLite, pytest, Vitest, Playwright. **MVP hiện tại:** frontend JS hiện hữu + Three.js r128, bundle path tracer khóa dependency qua esbuild, FastAPI và Blender 4.5.14/Cycles.

**Spec:** Phần 1–7 là thiết kế/roadmap; mục cập nhật dưới đây ghi rõ phần MVP đã làm và các việc còn lại. Quy ước scale được người dùng xác nhận: **2x = vân to gấp đôi**. Đã chốt hỗ trợ cả **Corona Physical và Corona Legacy**, chỉ workflow **IOR**, không cung cấp Disney Specular. Xem mục 8 trong `2026-10-17-corona-interaction-audit.md` để biết tương tác đã triển khai và giới hạn kiểm chứng native.

## Cập nhật triển khai MVP — 17/10/2026

- Đã thay HUD “32 passes” giả bằng progressive GPU path tracing thật trong viewport; mẫu tích lũy là số liệu thực. Raster vẫn là chế độ xem nhanh.
- Đã thêm nút render ảnh bằng Blender 4.5.14/Cycles trong tiến trình riêng. Render dùng GPU tương thích, denoise, AgX, scene tường/sàn gỗ; quả cầu final đặt chạm sàn và bỏ vòng đỡ để khớp ảnh tham chiếu. Khi render, UI dừng và giải phóng preview path tracer, backend nhả model upscale đã nạp khỏi VRAM.
- Đã thêm scale riêng từng vật liệu 1.0x–3.0x, bước 0.1; scale 2x dùng repeat 0.5 nên vân lớn gấp đôi. Base Color/Bump/Normal/Noise đi riêng và Noise có lựa chọn cổng nối.
- Đã thêm Corona Physical/Legacy theo từng vật liệu và IOR thực; exporter giữ map Normal riêng với Height Bump. Tên property Legacy và import/render native **chưa xác nhận trong 3ds Max/Corona**.
- Đã đồng bộ frontend, API, exporter, worker Cycles, bundle GPU path tracing và Blender runtime vào `Upgrade4K_Portable`. Bộ kiểm tra portable có test route, scale/export, ưu tiên VRAM, camera Y-up và quả cầu chạm sàn.
- Đã chạy Cycles GPU trên RTX 3050 6GB cho Physical/Legacy và Noise→Refraction/Roughness/IOR/Opacity/Displacement. Displacement hiện báo bump-only, chưa dịch chuyển silhouette. Ảnh kiểm tra gỗ tối 1024×1024/96 spp (Roughness 0.30, Bump 0.00) được lưu tại `Upgrade4K_Portable/outputs/material_renders/material_73efdfb4933d4680a7dc69cfafb8dfd0.png`.

## Trạng thái triển khai cập nhật — 17/10/2026

- Đã bổ sung MaterialDocument v2 trong SQLite với revision/CAS, lưu zero, migration v1 và đường dẫn portable tương đối; đã thêm progress, cancel, khôi phục trạng thái job và scheduler ưu tiên material.
- Đã chạy HTTP end-to-end trên loopback: lưu/đọc vật liệu, render Cycles GPU bằng job thật, tải PNG, và từ chối Host/Origin giả mạo. Kết quả cùng test matrix nằm trong [tài liệu nghiệm thu](../../rendering/material-studio-acceptance.md).
- Đã đồng bộ các module backend/frontend và Blender runtime cần thiết vào `Upgrade4K_Portable`. Đã thử RTX 3050 6GB ở 1024²/96 spp và 4096²/16 spp; lượt 4K là smoke test ổn định ở sample thấp, không phải nghiệm thu chất lượng final hay VRAM peak.
- Exporter giờ dùng tên texture an toàn không ghi đè basename trùng, package D5 là manifest hướng dẫn + PBR texture batch naming, và Noise V-Ray thử nối theo target được chọn. Literal Ruby/XML được escape và có test chống chèn mã.
- Review hồi quy bổ sung: trạng thái queued→preparing và kết quả job dùng compare-and-swap để hủy không bị ghi đè; autosave flush trên `pagehide` và có thể rebase sau rescan; upload map stream có giới hạn 512 MiB; Pillow giữ nguyên các guard mặc định; ZIP export từ thư mục tùy chọn tải qua token ngẫu nhiên có TTL.
- Còn mở: browser-driven E2E; load/render thật trong phiên bản 3ds Max/Corona, V-Ray, SketchUp và D5 mục tiêu; chất lượng final 4K/high-spp và VRAM peak trên nhiều GPU; chuyển folder portable sang máy sạch/ổ khác; đối chiếu ảnh với đúng map và ánh sáng người dùng. Giao diện local vẫn không được expose công khai vì chưa có xác thực ứng dụng.

Các checkbox trong phần kế hoạch ban đầu mô tả thiết kế đề xuất và tên file dự kiến, không phải danh sách cập nhật trạng thái theo từng commit; dùng tài liệu nghiệm thu ở trên làm nguồn trạng thái hiện hành. RTX 3050 6GB đã chạy smoke test, nhưng không thể suy ra mọi GPU 6GB chạy ngon 4K nhiều sample.

## 1. Phạm vi và bằng chứng baseline trước triển khai

Các phát hiện/bảng dưới đây ghi trạng thái ban đầu để giải thích lý do thiết kế; chúng không mô tả trạng thái code hiện tại. Xem mục “Cập nhật triển khai MVP” ở đầu tài liệu.

Ngày kiểm tra: 17/10/2026. Đã đọc source, ảnh đính kèm, kế hoạch cũ và tài liệu công nghệ chính thức; chưa chạy ứng dụng tương tác, chưa benchmark render, chưa kiểm chứng import trong 3ds Max/SketchUp/D5. Không suy ra lỗi runtime đã tái hiện từ phân tích tĩnh.

- Backend hiện là FastAPI/Python; frontend HTML/CSS/JS thuần. Studio nằm chủ yếu trong `app/static/app.js`, exporter trong `app/material_exporter.py`.
- Three.js vendored hiện là **r128**, OrbitControls/GLTFLoader kiểu global; không thể chỉ thêm script path tracer mới vào bộ thư viện này.
- `nvidia-smi`: **NVIDIA GeForce RTX 3050, 6144 MiB**, driver 610.88. GPU đủ để thử nghiệm cảnh studio nhỏ, không đồng nghĩa bảo đảm tốc độ hay 4K không OOM.
- Không thấy `blender` trong PATH; chưa kết luận máy chưa cài Blender ở nơi khác.
- Working tree có nhiều thay đổi sẵn của người dùng. Khi thực thi phải giữ nguyên và chụp baseline đúng working tree này, không lấy HEAD làm hiện trạng duy nhất.
- Kế hoạch cũ `plan-app-vat-lieu-3d.md` đã đề cập schema và giới hạn preview; cần thực hiện những nguyên tắc đó thay vì tiếp tục tăng hiệu ứng trên state rời rạc.

| Phát hiện | Bằng chứng source | Hệ quả |
|---|---|---|
| 32 passes chỉ là bộ đếm | `app/static/app.js:3234–3285`: tăng `rt.pass`, cuối vòng gọi `renderer.render` | Không có tích lũy mẫu đường đi ánh sáng; đợi đủ 32 không tăng hội tụ vật lý |
| Denoising chưa có | `app/static/app.js:2619–2626`: hàm noise/pass rỗng | HUD gây hiểu nhầm về chất lượng |
| HDR đang là canvas màu thông thường | `app/static/app.js:2232–2318` | PMREM có ích cho raster nhưng không biến ảnh LDR thành HDR đo ánh sáng |
| GI là đèn fill/ambient, contact shadow là ảnh gradient | `app/static/app.js:2597–2672` | Không tính bounce và tiếp xúc hình học thực |
| Normal và roughness tự suy từ độ sáng ảnh màu | `app/static/app.js:3304–3478` | Màu vân bị coi thành độ cao; độ nhám không được đo; clearcoat 0.65/0.18 bị ép |
| Giá trị 0 bị thay bằng mặc định | `app/static/app.js:3440,3467–3474,4259–4262,4360` | Bump/roughness/level bằng 0 có thể không được giữ đúng |
| Map tải song song ghi lên cùng material | `app/static/app.js:4322–4367` và callback base-color | Normal nguồn và normal tự sinh có thể ghi đè theo thứ tự tải; chuyển A sang B có thể nhận callback A |
| Noise được dùng như normal không xét slot | `app/static/app.js:4328–4344` | Preview khác exporter nối noise vào roughness/refraction/IOR |
| Scale chỉ cập nhật một phần | `app/static/app.js:3708–3727` | Roughness, bump nguồn, clearcoat và từng material chưa đồng bộ |
| Nút “4K” là snapshot raster | `app/static/app.js:2821–2872` | Kích thước logical 2560×1440, còn phụ thuộc DPR; không bảo đảm đúng 3840×2160; các lượt jitter bị render cuối ghi đè |
| Dữ liệu preview bị giảm còn JPEG 1024 | `app/material_exporter.py:129–149` | Map dữ liệu mất chính xác, mất alpha/bit depth; không dùng làm nguồn final |
| Exporter chưa có chuẩn UV thống nhất | `app/material_exporter.py:403,620,764,842` | SketchUp hard-code 1200×2400mm; D5 JSON tự sinh cần kiểm chứng định dạng/import thực tế |

Ảnh người dùng cho thấy vùng highlight mạnh, gỗ có cảm giác phủ nhựa và nền thiếu liên kết ánh sáng. Đây là nhận xét thị giác; nguyên nhân cụ thể phải xác nhận bằng thử A/B. Raster vẫn là render và có thể đẹp; vấn đề ở đây là cách tính, dữ liệu và nhãn tính năng chưa đáp ứng mục tiêu kiểm tra vật liệu thực tế.

## 2. So sánh phương án và quyết định đề xuất

| Phương án | Ưu điểm | Hạn chế | Quyết định |
|---|---|---|---|
| Nâng raster + HDRI + AO | Ít thay đổi, thao tác nhanh | Không giải quyết đầy đủ phản xạ/bounce và ảnh final | Dùng làm preview nhanh |
| Path tracing frontend + Cycles GPU final | Xem tương tác và có pipeline ảnh thật, giữ UX trong app | Hai adapter phải hiệu chuẩn; thêm runtime Blender | **Đề xuất** |
| Engine thương mại/host 3ds Max render | Tương thích tốt hơn với material native đúng engine | Phụ thuộc cài đặt, giấy phép, phiên bản và tự động hóa host | Mở rộng nếu bắt buộc giống Corona/V-Ray |

Corona engine chính dùng CPU; GPU denoising không biến nó thành GPU renderer. Nếu cần GPU theo hệ Chaos thì phải đánh giá V-Ray GPU/Vantage riêng. Không đặt tên backend Three.js hay Cycles là “Corona Realtime”.

Mục tiêu v1: giữ workflow chỉnh Corona với Base Color, Bump, Noise và cổng đích; vật liệu gỗ/melamine là bộ nghiệm thu đầu tiên. Refraction Amount/map phải có ngay trong phạm vi vì người dùng đang sử dụng, không loại khỏi v1 theo giả định vật liệu đục. Caustics, displacement thật và các lobe nâng cao cần capability rõ ràng. Sphere + shader ball + tấm ván đúng kích thước, cùng cảnh reference tường/sàn/cầu. Không viết ray tracer riêng và không đưa Unreal/Unity vào ứng dụng hiện tại chỉ để render một vật liệu.

## 3. Nền tảng vật liệu và màu sắc

### MaterialDocument v2

- `schemaVersion: 2`, `id: string` ổn định, `revision: integer`, `name`.
- `textures`: baseColor, roughness, normal, height, metalness, opacity, clearcoatRoughness; mỗi slot có assetId, channel, colorSpace, provenance (`source` hoặc `estimated`), normalConvention nếu cần. Giữ Noise như node nguồn và lưu connections tới cổng đích; không tự coi tên Noise là normal hoặc roughness.
- `connections`: sourceAssetId, destinationSlot, enabled, mapAmount, channel, invert, inputRange/outputRange, colorSpace và UV transform. Các giá trị default/range phải lấy từ material class và phiên bản Corona thực tế, không tự đặt để vừa shader Three.js.
- `surface`: baseColorWeight, roughnessFactor, metalness, ior thực, normalStrength, heightMeters, clearcoat, clearcoatRoughness.
- `uv`: mode (`uv` hoặc `physical`), scale, baseRepeatU/V, offsetU/V, rotationDegrees, anchor [0.5,0.5], physicalWidthMeters/physicalHeightMeters khi biết.
- `rendererOverrides`: giữ riêng tính năng native; `capabilities` báo khả năng preview/export. JSON phải giữ độ chính xác số, không round theo hiển thị.
- Lưu SQLite phía backend, có export/import material.json. Revision chống ghi đè cập nhật cũ; không dựa vào chỉ số dòng hay tên file để nhận diện vật liệu.

Migration: giữ nguyên bản v1. Với dữ liệu chắc chắn sinh từ slider normalized cũ, có thể chuyển một lần theo ý định cũ `1 + 1.5*x`, gắn metadata migration. Dữ liệu 0..1 không rõ nguồn không được tự động chuyển. Người dùng đã chọn chỉ IOR: UI nhập IOR thực, lưu nativeValue; không có selector Disney Specular. Legacy có thể cần Fresnel IOR và Refraction IOR riêng theo native contract, Physical dùng contract của Physical. Giới hạn input và property name kiểm chứng theo plugin version, không dùng cùng một range/field mù quáng.

### Quy tắc ảnh và shader

- BaseColor là sRGB; normal/height/roughness/metalness là dữ liệu tuyến tính không áp gamma màu. Decode profile màu có chủ đích; không giữ pixel bằng mọi giá để thay cho quản lý màu.
- Map nguồn ưu tiên hơn map ước lượng. Không tự sinh normal/roughness mỗi lần đổi vật liệu nếu đã có map đúng.
- Ảnh màu đơn không đủ xác định phản xạ/độ cao vật lý. Chế độ “ước lượng từ ảnh” là lựa chọn có nhãn, không coi là đo vật liệu. Một tấm melamine in hình gỗ không nhất thiết có rãnh trùng vân gỗ.
- Scalar roughness nhân roughness map theo contract đã công bố; nếu map đã chứa giá trị roughness tuyệt đối thì factor mặc định 1. Không để UI 0.75 nhưng shader thực tế nhân thêm map 0.3 mà không giải thích.
- Khi tắt bump, normal/height/clearcoat-normal phải theo đúng policy để không còn độ gồ ghề ẩn. Khi có cả height và normal, dùng kết hợp có định nghĩa hoặc ưu tiên normal; không cộng hai lần cùng chi tiết.
- Clearcoat theo preset và material, không hard-code khi tải texture. Phân biệt gỗ mộc, melamine matte/satin và gỗ phủ bóng.
- Tải asset theo materialId + revision + request token; chỉ commit bộ texture khi token vẫn hiện hành. Bỏ kết quả cũ, giải phóng resource. Chia sẻ pixel cache được nhưng UV state không được rò giữa các vật liệu.
- Dùng HDRI nguồn thực `.hdr/.exr`, đóng gói local với license. Raster dùng PMREM; path tracer dùng nguồn HDR phù hợp backend. Studio có area lights và hình học đơn vị mét; bỏ lớp contact-shadow giả trong path tracing.
- Bắt đầu với AgX cho preview/final nếu backend hỗ trợ. AgX của hai engine không mặc nhiên giống pixel; kiểm chứng bằng chart màu và gray ball. Nếu cần parity chặt, dùng cùng transform OCIO/LUT có kiểm chứng. Denoise linear HDR trước display transform; EXR giữ linear, PNG có transform một lần.

## 4. Realtime renderer

Tài liệu upstream hiện có WebGPUPathTracer và entry `three-gpu-pathtracer/webgpu`; package main đọc ngày kiểm tra yêu cầu Three >=0.185.0, BVH >=0.9.15. Đây là trạng thái nhánh main, không coi là bản npm đã phát hành hoặc đã thử trên máy này.

1. Thử cảnh chuẩn nhỏ với bản package phát hành có API cần thiết; nếu chưa phát hành thì pin commit đầy đủ và ghi lý do. Khóa Three, addon, BVH, path tracer và dependencies trong lockfile; asset build local cho portable.
2. Feature-detect WebGPU adapter/device, secure context và giới hạn texture/buffer. Không chỉ kiểm tra có `navigator.gpu`; không đồng nhất WebGPU với dùng RT cores như OptiX.
3. Nếu WebGPU không đạt điều kiện, giữ raster rõ tên và vẫn có nút render Cycles. Chỉ thêm nhánh WebGL2 path tracer phiên bản đã kiểm chứng nếu thật sự cần; tránh phải bảo trì ba renderer ngay v1.
4. `RenderController` state: `raster → interacting → preparing → accumulating → denoising → ready`, thêm `paused/error/deviceLost`.
5. Kéo camera/slider: raster hoặc low-resolution path tracing. Dừng thao tác khoảng 250–500ms mới tích lũy đầy đủ. Đổi camera, vật liệu, UV, đèn, HDRI, model hoặc kích thước phải invalidate đúng bộ đệm. Turntable không được báo hội tụ khi vẫn quay.
6. HUD đọc sample thực từ engine; số lần gọi renderSample không đồng nghĩa spp. Dùng min samples để quyết định mọi pixel hoàn tất, average cho hiển thị. Bỏ pass giả và timer hoàn thành giả.
7. Khởi đầu benchmark với 64/128/256 spp, 4–8 bounces cho vật liệu đục; đó là preset thử, không bảo đảm hết noise. Denoiser OIDN của backend chỉ bật sau khi đủ mẫu và đã xác nhận cách tích hợp của phiên bản khóa. Cho so raw/denoised để kiểm tra mất vân.
8. LRU texture cache, dispose render targets/PMREM/textures/BVH khi thay cảnh; pause khi tab ẩn. Device loss phải chuyển trạng thái và khôi phục/fallback có thông báo.

Mục tiêu đo sau triển khai: thao tác raster 30fps trở lên ở viewport 1280×720 cảnh chuẩn trên GPU này, chỉnh tham số phản hồi dưới 100ms sau khi asset sẵn sàng. Ghi time-to-first-image và thời gian đạt 64/128/256 spp; chưa cam kết final 4K mất bao nhiêu giây.

## 5. Nút Render ảnh GPU

Toolbar: `[Realtime] [Render ảnh…] [Vân 1.0x] [Ánh sáng] [Chụp preview] [Toàn màn hình]`. Tận dụng nút chụp cũ nhưng đặt tên đúng; render ảnh là hành động riêng.

- Panel render: 1920×1080, 2560×1440, 3840×2160; preset Draft 64, Standard 256, High 512 samples tối đa; adaptive sampling/noise threshold và denoise theo preset kiểm chứng. PNG mặc định, EXR cho hậu kỳ.
- Chụp SceneSnapshot bất biến: material revision, model/geometry hash, camera, FOV và framing, HDRI/rotation/exposure, lights, units, resolution, sampling và color pipeline. UI tiếp tục sửa bản mới mà job cũ không đổi giữa chừng.
- SceneSnapshot dùng hệ tọa độ Y-up, mét; adapter Cycles chuyển nhất quán sang Blender Z-up cho geometry, normal, camera và lights. Test orientation bằng checker bất đối xứng. Dùng cùng model GLB đã kiểm tra UV/normals thay vì hai model nhìn gần giống.
- FastAPI nhận job, worker gọi Blender headless với script cố định đọc JSON. Chọn đúng GPU OptiX qua device enumeration, xác nhận log GPU; CUDA là fallback có trạng thái, không âm thầm báo GPU khi chạy CPU.
- Render trong process riêng, không block event loop API. Job lưu SQLite: queued/preparing/rendering/denoising/completed/failed/cancelled; có cancel, timeout, phục hồi trạng thái sau restart.
- API đề xuất: `POST /api/render/jobs`, `GET /api/render/jobs/{id}`, `GET /api/render/jobs/{id}/events` (SSE), `POST /api/render/jobs/{id}/cancel`, `GET /api/render/jobs/{id}/result`. GET capabilities báo backend/device/version.
- Tiến độ từ log/worker; giai đoạn preparing hoặc adaptive sampling không có phần trăm đáng tin thì hiện trạng thái thay vì số giả. ETA chỉ từ tốc độ đã đo, có thể trống.
- Đọc ảnh hoàn tất và xác nhận kích thước/format trước báo thành công. Ghi metadata engine, device, settings, revision và hash cạnh ảnh. Ghi file tạm rồi rename atomically.

### Ngân sách GPU 6GB

Một texture RGBA8 4K có mipmaps khoảng 85 MiB; float targets, atlas, BVH và denoise cần thêm đáng kể. Không tải cả thư viện vật liệu lên GPU cùng lúc.

- Studio vật liệu được ưu tiên cao nhất, người dùng không chạy upscale đồng thời. Dùng chế độ GPU độc quyền đơn giản, không xây scheduler chia tài nguyên phức tạp cho hai tác vụ đồng thời. Nếu từng chạy upscale thì unload/move CPU model còn giữ trước render; `empty_cache()` không giải phóng tensor đang còn tham chiếu. Không tự giảm chất lượng để dự phòng một job upscale không chạy.
- Khi Cycles chạy, pause path tracing frontend và giải phóng buffer nặng; giữ ảnh preview hoặc raster nhẹ. Scheduler backend không điều khiển VRAM browser trực tiếp, cần handshake UI và giới hạn riêng.
- Asset proxy 1K/2K cho realtime; final dùng nguồn đầy đủ trong ngân sách. Không lấy JPEG preview làm normal/height final.
- OOM: lưu lỗi, trả quyền GPU, cho chọn chất lượng thấp hơn; không âm thầm xuất 2K dưới nhãn 4K. Xem tile render là tối ưu cần thử, không bảo đảm loại bỏ mọi OOM.
- Phân phối Blender dạng runtime tùy chọn/pin bản LTS patch đã thử; kiểm tra license/notice khi đóng gói. Backend Windows dùng runtime Windows; Docker phải có runtime và driver GPU trong container, không trỏ trực tiếp tới exe Windows.

## 6. Scale vân riêng từng vật liệu

Quy ước đã chốt: **1x giữ nguyên; 2x vân to gấp đôi theo mỗi chiều; 3x vân to gấp ba**. Không resize ảnh gốc.

- Popover nút `Vân 1.0x`: slider 1.0–3.0 bước 0.1, ô nhập cùng giới hạn, presets 1/1.5/2/2.5/3 và Reset 1x. Có giá trị 1.1, 2.2 đúng yêu cầu. Chỉ tác động material đang chọn.
- Theo UV: `repeatU = baseRepeatU / scale`, `repeatV = baseRepeatV / scale`; neo trung tâm bằng cùng transform trên mọi map. Với baseRepeat=(1,1), scale 2 có repeat=(0.5,0.5), scale 2.2 có repeat≈(0.454545,0.454545). Không dùng scale làm repeat trực tiếp.
- Theo physical: texture coverage=(physicalWidth×scale, physicalHeight×scale). Nếu chưa biết kích thước vật lý, ghi scale tương đối; không tự coi mọi ảnh là 1200×2400mm.
- BaseColor/normal/height/roughness/metalness/opacity/clearcoat dùng cùng UV transform khi đồng đăng ký. Map riêng khác tỷ lệ cần transform slot có định nghĩa; UI advanced, không nhân scale hai lần.
- Scale tăng kích thước ngang của vân, không tự tăng heightMeters. Giữ tỷ lệ ảnh, rotation/offset và UV mesh. Sphere có méo UV tự nhiên; dùng thêm tấm ván và checker để kiểm tra kích thước.
- Persist theo materialId/revision; chuyển A→B→A hoặc reload không mất scale, không ảnh hưởng B. Undo/redo gộp một lần kéo slider thành một thao tác.
- Export qua adapter: 3ds Max dùng UV tiling đã chuyển; SketchUp dùng kích thước texture vật lý; Cycles Mapping node dùng đúng reciprocal. Mỗi adapter phải test cách hiểu anchor/rotation/UV thực tế.

## 7. Đa phần mềm và bảo mật

Không hứa “giống 100% Corona/V-Ray” từ Three.js/Cycles. Cùng PBR input vẫn khác BSDF, tone mapping, ánh sáng và đơn vị; cần reference render native.

- Ưu tiên xác nhận 3ds Max Corona và V-Ray; ghi phiên bản host/plugin. Tách mapping normal, height, roughness, glossiness, IOR, clearcoat, UV. Không swallow lỗi property rồi báo import hoàn chỉnh.
- SketchUp cơ bản không mặc nhiên mang toàn bộ PBR V-Ray; phân biệt texture material và adapter V-Ray riêng.
- D5 `.d5mat` JSON hiện tại chưa có bằng chứng import native; không chứng nhận hỗ trợ chỉ vì tạo được file. Kiểm chứng định dạng/API chính thức và import thật; nếu không có, xuất PBR pack + manifest và ghi rõ cần gán map thủ công.
- Giữ renderer-specific overrides, báo unsupported/lossy conversion, tránh âm thầm thay normal bằng bump.
- Endpoint `full-image` hiện nhận đường dẫn tùy ý và trả file sau kiểm tra tồn tại; chưa thấy containment tại handler. CORS hiện wildcard. Khi bổ sung worker GPU phải xử lý ranh giới file/process, nhất là dự án có launcher ngrok.
- API asset dùng assetId đã đăng ký, đường dẫn resolved nằm trong root người dùng chọn, kiểm tra reparse/symlink và extension + decoder/magic; limit số pixel và kích thước file. Root nhập từ UI có quyền rõ ràng, không mở toàn ổ đĩa qua request tùy ý.
- Không nhận Python/MAXScript/Ruby thực thi từ client cho render. Chỉ dùng worker script tin cậy và JSON validated; subprocess argv không shell, output dưới thư mục job, không cho path traversal. Escape literal riêng cho exporter script/XML.
- Local service mặc định bind loopback, kiểm tra Origin/Host/session token cho thao tác ghi; remote phải có authentication/authorization, CORS allowlist và quyền job/file. Không bật public GPU render endpoint theo mặc định.

## 8. Công việc triển khai theo thứ tự

Các file mới dưới đây là roadmap kiến trúc còn lại. Mỗi task: viết test hành vi thất bại trước, chạy xác nhận, triển khai, chạy lại test liên quan, review diff; commit chỉ scope task, không gom thay đổi sẵn của người dùng. Các checkbox chưa đánh dấu là việc chưa hoàn tất trong roadmap, không phủ nhận những hạng mục MVP nêu ở đầu tài liệu.

### Task 1 — Baseline và thử engine (1–2 ngày kỹ thuật ước lượng)
- [ ] Ghi baseline screenshot + metadata từ working tree hiện tại; kiểm tra model UV/normals và tài nguyên mẫu.
- [ ] Tạo `tools/render_probe/` cho cảnh checker, gray ball, melamine; test WebGPU adapter/path tracer và Cycles OptiX trên GPU hiện tại.
- [ ] Ghi phiên bản package phát hành/commit, lockfile, device, VRAM peak, time-to-first-image và samples/time trong `docs/rendering/benchmark.md`.
- [ ] Gate: có bounce/reflection thực, sample buffer thực, ảnh PNG đúng kích thước; nếu không đạt WebGPU thì dùng raster + Cycles, ghi quyết định trước Task 4.

### Task 2 — MaterialDocument và asset pipeline (2–4 ngày)
- [ ] Tạo `app/material_schema.py`, `app/material_repository.py`, `app/material_assets.py`, `app/static/studio/material-document.ts`, `app/static/studio/texture-loader.ts`; nối `app/main.py` và exporter cũ qua adapter.
- [ ] Interface: `MaterialDocumentV2`; `loadTextureSet(document, token): Promise<TextureSet>`; `save_material(document, expected_revision)` trả revision mới hoặc conflict.
- [ ] Test `tests/test_material_schema.py`, `tests/test_material_repository.py`, `tests/studio/texture-loader.test.ts`: số 0 hợp lệ; NaN/Infinity bị từ chối; migration IOR không chạy hai lần; A tải chậm sau B không ghi lên B; thiếu map không giữ map cũ; reload giữ params.
- [ ] Phân loại slot ngữ nghĩa, PNG/lossless cho data maps, cache có provenance và đổi file làm invalidation. Chuẩn hóa clearcoat/roughness semantics.

### Task 3 — Scale hoàn chỉnh trước khi thay renderer (1–2 ngày)
- [ ] Tạo `app/static/studio/uv-transform.ts`, `app/static/studio/scale-control.ts`; sửa `app/static/index.html`, `style.css`, bridge trong `app.js`.
- [ ] Interface: `computeUvTransform(uv): Matrix3`, `setMaterialScale(materialId, scale)` cập nhật document + renderer invalidation + persist.
- [ ] Test `tests/studio/uv-transform.test.ts`, `tests/e2e/material-scale.spec.ts`: 1/1.1/2/2.2/3, reciprocal chính xác, neo tâm, mọi map trùng, height không đổi, A/B độc lập, reload và undo.

### Task 4 — Studio module và realtime thật (3–5 ngày)
- [ ] Tạo `package.json`, lockfile, `vite.config.ts`, `app/static/studio/render-controller.ts`, `raster-renderer.ts`, `pathtrace-renderer.ts`, `scene-builder.ts`, `color-pipeline.ts`; build ra `app/static/dist/` để portable không cần Node lúc chạy.
- [ ] Interface renderer: `setScene(snapshot)`, `invalidate(reason)`, `setQuality(preset)`, `getStats()`, `pause()`, `dispose()`. RenderStats có engine, state, sampleMin/Avg, elapsedMs; không tăng sample theo timer.
- [ ] Chuyển từng entry Studio khỏi globals r128; đổi addon cùng version, tránh giữ hai THREE trong cùng scene. Phần upscale/crop vẫn qua app.js cũ.
- [ ] Test `tests/studio/render-controller.test.ts`, `tests/e2e/realtime.spec.ts`: reset do UV/light/camera/model, turntable, denoiser unavailable, tab ẩn, device loss, đổi material 100 lần không tăng resource không giới hạn.
- [ ] Chụp raw/denoised tại nhiều mức spp, so reference vật liệu chuẩn; kiểm tra GI và contact shadow khi di chuyển vật thể.

### Task 5 — SceneSnapshot và render job GPU (3–5 ngày)
- [ ] Tạo `app/rendering/schema.py`, `routes.py`, `jobs.py`, `cycles_worker.py`, `gpu_scheduler.py`, `tools/blender/render_material.py`, `app/static/studio/render-panel.ts`; cập nhật `main.py`, `upscaler.py` cho scheduler chung.
- [ ] Interface: `submit_render(snapshot): JobId`, `cancel_render(id)`, `acquire_gpu(owner)`; snapshot immutable; worker trả progress/result có backend/device thực.
- [ ] Test `tests/test_render_jobs.py`, `tests/test_render_security.py`: input invalid/path traversal bị từ chối, duplicate submit xử lý idempotency, cancel tiến trình con, worker crash/OOM/restart, event stream reconnect, output chưa hoàn tất không download.
- [ ] Integration có GPU: cùng snapshot render PNG 1920×1080 và 3840×2160, decode xác nhận; camera framing/UV/color không đảo; khi thiếu OptiX có thông báo fallback; upscale và render không tranh nhau scheduler.

### Task 6 — Adapter đa phần mềm và hồi quy (2–4 ngày)
- [ ] Tách dần `app/material_exporter.py` sang `app/material_adapters/{corona,vray,sketchup,d5,cycles}.py`, cùng đọc v2; giữ API package hiện có.
- [ ] Interface: `export_material(document, target_version): ExportResult` gồm files, warnings, supportedFields; dùng chung hàm transform và asset registry.
- [ ] Test `tests/test_material_exports.py`: map đúng slot, IOR/roughness đúng semantics, UV reciprocal, Unicode/quote/path có khoảng trắng, không cùng basename ghi đè texture khác.
- [ ] Import thật trong từng host/plugin có sẵn, render checker + vật liệu đại diện. Chưa có host thì ghi chưa verified, không biến kiểm tra chuỗi script thành chứng nhận tương thích.

### Task 7 — Nghiệm thu và đóng gói (2–3 ngày)
- [ ] Test e2e scan → chọn material → scale → realtime → render → cancel/retry → download → export.
- [ ] Chạy bộ fixture gồm checker, gray dielectric, gỗ matte, melamine satin, phủ bóng, đá, kim loại; camera/HDRI/exposure cố định. So raw với reference hội tụ cao; metric vùng ảnh + review highlight, contact, vân; không chỉ dựa SSIM.
- [ ] Kiểm tra build offline, runtime Blender, license, missing GPU/driver, asset cache cleanup và launch Windows ẩn cửa sổ.
- [ ] Các lệnh dự kiến sau khi tạo test/config: `python -m pytest tests`, `npm run test -- --run`, `npm run build`, `npx playwright test`. Tách GPU/native-host tests để không báo pass giả khi môi trường bỏ qua.

Ước lượng tổng **14–25 ngày kỹ thuật**, không phải cam kết lịch; phụ thuộc asset PBR, compatibility WebGPU, thời gian hiệu chuẩn và phần mềm đích. Mốc đầu nên giao MaterialDocument + scale + một fixture render đúng để kiểm chứng hướng đi trước khi mở rộng toàn bộ UI.

## 9. Tiêu chí chấp nhận

1. HUD phản ánh engine và sample thực; không dùng nhãn Corona/denoising khi không có backend tương ứng.
2. Roughness=0, bump=0, clearcoat=0 hoạt động đúng; preset matte không bị loader ép lại bóng.
3. Scale 2x làm vân to hai lần theo mỗi chiều, map đồng bộ và lưu riêng material; export áp cùng ý nghĩa.
4. Render có ánh sáng gián tiếp/phản xạ và bóng tiếp xúc phụ thuộc geometry; ảnh được so với reference có cùng thông số.
5. 4K là đúng 3840×2160 không phụ thuộc DPR; metadata ghi GPU/backend; cancel/error không để UI treo.
6. Không có sai màu do double gamma; khử nhiễu không xóa vân rõ rệt so raw/reference. Nếu chỉ có ảnh màu thì ghi rõ các tham số bề mặt là giả định.
7. Không báo parity tuyệt đối đa engine; bảng capability và kiểm chứng native được giao cùng sản phẩm.

## 10. Review focus

- Giá trị 0, dữ liệu v1 không rõ IOR: Task 2 và 4.
- Callback cũ hoặc texture được share làm đổi vật liệu khác: Task 2 và 3.
- Khác hệ tọa độ, UV, color transform giữa Three và Blender/export: Task 4–6.
- 6GB VRAM có browser + PyTorch + Cycles, cancel và crash: Task 4,5,7.
- Đường dẫn tùy ý, script injection và remote exposure: Task 5,6,7.

## 11. Nguồn công nghệ đã đối chiếu

- [Three.js Color Management](https://threejs.org/manual/pages/color-management.html): sRGB color maps và non-color data maps.
- [three-gpu-pathtracer upstream](https://github.com/gkjohnson/three-gpu-pathtracer): backend và hạn chế; phải khóa version.
- [Package manifest tại main](https://raw.githubusercontent.com/gkjohnson/three-gpu-pathtracer/main/package.json): dependency floor hiện tại, không thay thế kiểm tra bản phát hành.
- [WebGPUPathTracer API](https://gkjohnson.github.io/tools/docs/three-gpu-pathtracer/webgpu/WebGPUPathTracer/): accumulation, invalidation, sample counts và denoiser.
- [Blender command line](https://docs.blender.org/manual/en/5.1/advanced/command_line/arguments.html): chạy nền và Cycles device.
- [Blender GPU rendering](https://docs.blender.org/manual/sr/4.5/render/cycles/gpu_rendering.html): các backend GPU và bộ nhớ.
- [Blender Color Management](https://docs.blender.org/manual/fr/4.5/render/color_management.html): view transform và AgX.
- [Chaos Corona requirements](https://support.chaos.com/hc/en-us/articles/4665349542417-What-are-the-system-requirements-of-Corona): CPU rendering và GPU denoise.

Tự rà soát: các yêu cầu realtime, nút final GPU, scale riêng và exporter đều có task/test. Blender 4.5.14 portable đã chạy render GPU trên RTX 3050; còn chưa xác nhận ma trận GPU/driver, hiệu năng 4K trên card 6GB, bản phát hành sạch sau di chuyển, và native-host compatibility trong 3ds Max/Corona. Những mục đó có gate ở Task 1/6/7, không được coi là đã đạt.
