# Kế hoạch công nghệ và trạng thái triển khai: Studio Vật liệu 3D

**Cập nhật:** 18-10-2026  
**Trạng thái:** Luồng cốt lõi, preview realtime có khử nhiễu, render hàng loạt, tiến độ 0–100% và tên ảnh theo vật liệu đã triển khai trên RTX 3050 6 GB. Bản portable đang ở v1.2; nghiệm thu similarity 80%, host native và máy Windows thứ hai còn chờ kiểm thử đối chiếu.

## 1. Mục tiêu và quyết định đã chốt

Studio nhận các map vật liệu, cho chỉnh tham số và UV, xem realtime, chạy một lượt render Cycles chất lượng cao riêng, rồi xuất gói phù hợp từng phần mềm. Mục tiêu là giúp đánh giá một vật liệu có đủ map và thông số, không suy diễn roughness, bump hay IOR từ ảnh màu.

Các quyết định của người dùng:

- Có hai kiểu Corona: Physical và Legacy.
- Dùng IOR; không triển khai workflow Disney Specular.
- Noise map mặc định nối Refraction Amount, có thể đổi cổng.
- Scale 2.0x có nghĩa vân lớn gấp đôi; hệ thống giảm số lần lặp UV theo nghịch đảo scale.
- Vật liệu được ưu tiên GPU; không chạy upscale đồng thời với xử lý vật liệu.
- Máy mang đi cần GPU tối thiểu 6 GB VRAM.

## 2. Kiến trúc hiện tại

Ứng dụng dùng FastAPI cho dịch vụ cục bộ và giao diện HTML/CSS/JavaScript hiện có. Không đưa một framework UI mới vào app. SQLite lưu material documents có revision; endpoint kiểm tra revision trước khi ghi để tránh ghi đè thay đổi cũ. Ảnh và runtime được lưu tương đối với thư mục ứng dụng portable khi có thể.

| Lớp | Công nghệ | Trách nhiệm |
|---|---|---|
| Giao diện | HTML/CSS, JavaScript hiện có | Quét thư mục, gán map, thông số, scale, queue render, trạng thái và tải kết quả |
| Raster preview | Three.js, WebGL | Phản hồi tức thì, fallback khi GPU path tracer không chạy được |
| Realtime chất lượng cao | three-gpu-pathtracer, WebGL | Tích lũy mẫu dần, đặt lại mẫu khi đổi vật liệu/camera/đèn |
| Lưu dữ liệu | SQLite v2 + JSON material document | Revision, migration, compare-and-swap, khôi phục draft phía trình duyệt |
| Render ảnh cuối | Blender portable 4.5.14 + Cycles GPU | Process riêng, queue tuần tự, denoise, hủy, kiểm tra PNG trước khi cho tải |
| Export | Adapter riêng theo phần mềm | MAXScript cho 3ds Max, script cho SketchUp, gói texture và manifest cho D5 |

## 3. Material document và semantics

Mỗi vật liệu lưu map riêng, tham số, tên xuất, kiểu Corona, cổng noise và scale texture. Path được chuẩn hóa tương đối nếu map nằm bên trong portable root; map ngoài thư mục tiếp tục tham chiếu theo path đầy đủ. Lưu nhiều vật liệu có revision riêng.

Map được diễn giải như sau:

- Base Color: sRGB.
- Height/Bump, Normal và Noise: map dữ liệu, dùng Non-Color.
- Height và Normal là hai nguồn riêng. Một bộ map có thể có cả hai; người dùng chọn cách gán bump/normal.
- Noise target hỗ trợ Refraction, Roughness, IOR, Displacement, Opacity hoặc không nối; mặc định là Refraction.
- Noise map không tự sinh từ ảnh màu. Không có roughness hoặc bump map thì chỉ dùng giá trị số và có thể nhận cảnh báo/giới hạn.

Các tham số vật liệu chính là Level, Roughness, Bump Amount và IOR. Có thêm các field nâng cao như clearcoat, opacity, anisotropy, translucency, refraction amount và mode Physical/Legacy. Renderer adapter cảnh báo khi một field không có ánh xạ tương đương.

Scale texture là số từ 1.0x đến 3.0x, bước 0.1. Scale 2.0x giảm repeat UV còn một nửa để vân trên bề mặt to gấp đôi. Giá trị được lưu theo từng material, không áp lên toàn bộ thư viện.

## 4. Preview realtime và điều phối GPU

Raster preview tiếp tục hoạt động trong khi GPU path tracer biên dịch hoặc không tương thích. Khi khả dụng, path tracer dùng môi trường có dữ liệu pixel CPU để lập bảng lấy mẫu ánh sáng, tích lũy đến 1024 spp và khử nhiễu edge-aware tại các mốc 4–1024 spp. Hình đã khử nhiễu gần nhất giữ trên màn hình giữa các mốc để người dùng không thấy nhiễu thô chớp tắt. Thay đổi map, tham số, camera hoặc môi trường sẽ reset pass để tránh trộn mẫu cũ vào hình mới.

Realtime là preview GPU trong trình duyệt; không gọi nó là Corona Realtime và không cam kết giống pixel với Cycles/Corona. Smoke test mới đạt 1024 spp trên RTX 3050 6 GB; mục tiêu người dùng “giống ít nhất 80%” chưa được xác minh bằng so sánh ảnh song song. Môi trường studio tạo bằng Canvas 2D cần được chuyển từ sRGB sang tuyến tính trước khi path tracer đọc trực tiếp dữ liệu CPU. Source hiện tạo DataTexture Float32, giải mã transfer function sRGB và gắn NoColorSpace để tránh bị path tracer coi màu sRGB là dữ liệu tuyến tính hoặc giải mã hai lần. Kiểm thử riêng xác nhận giá trị xám sRGB 128/255 trở thành khoảng 0.216 tuyến tính.

Khi bật render cuối, preview GPU được dừng và giải phóng trước khi Blender nhận GPU; sau khi job kết thúc, preview có thể được khôi phục. Bộ điều phối GPU ngăn upscale và material render tranh GPU đồng thời; upscale giải phóng model trước khi nhường tài nguyên.

Các lỗi thực tế đã được sửa: môi trường trước đây là CanvasTexture nhưng path tracer cần mảng pixel CPU; sau khi đổi sang DataTexture, màu sRGB còn cần được tuyến tính hóa. Một handler scale từng tham chiếu ba ô U/V/rotation đã bỏ khỏi giao diện; handler nay dùng giá trị trong material state nếu control nâng cao không có.

## 5. Render ảnh thật

Nút render ảnh trên toolbar mở dòng cài đặt riêng với cạnh dài 1K/2K/4K, tỉ lệ có sẵn hoặc kích thước tự nhập, 64–1024 spp và denoise. Nút render hàng loạt cạnh nút xuất thư viện dùng lại dòng cài đặt đó, chụp snapshot tối đa 100 vật liệu đang chọn và giữ nguyên map/thông số riêng của từng vật liệu. Cả hai gửi camera, model, góc đèn và preset môi trường đến local API. Queue chạy một Blender process tại một thời điểm; batch chạy tuần tự để chỉ một render giữ GPU/VRAM. Tiến độ đơn được tính theo Cycles Sample hiện tại; batch gộp tiến độ từng vật liệu thành phần trăm chung. Job lưu trạng thái và tiến độ trong SQLite, có idempotency key, hỗ trợ hủy và tiếp tục sau lỗi riêng lẻ. Ảnh PNG chỉ được công bố sau khi kiểm tra định dạng và kích thước.

Ảnh batch nằm trong `outputs/material_renders/<batch-id>/<tên-vật-liệu>/<tên-vật-liệu>.png`. Tên file theo tên hiển thị của vật liệu, được làm sạch theo quy tắc Windows; thư mục tên vật liệu trùng được nối mã vật liệu để tránh ghi đè. Ảnh đơn cũng dùng tên vật liệu trong thư mục render-id riêng. Các ảnh đã hoàn tất vẫn còn khi người dùng hủy batch hoặc một vật liệu bị lỗi.

Cycles denoise ảnh cuối. Trên RTX 3050 6 GB đã xác minh luồng browser-to-GPU ở 2048x2048/256 spp; các job kiểm tra trước đây đạt 4096x4096 ở sample thấp hơn và một lượt 4096x4096/96 spp trên đúng bộ map thử. Một lượt batch hai vật liệu 256x256/16 spp cũng đã hoàn tất bằng runtime Blender trong portable. Đây không phải bảo đảm hiệu năng cho mọi card 6 GB, driver, map hoặc preset.

Ảnh mẫu có thể khác reference vì màu, roughness, height, IOR, UV, camera, ánh sáng và tone mapping đều ảnh hưởng kết quả. Ảnh render đích không đủ để suy ra những tham số vật lý này. Muốn kết luận khớp Corona cần cùng source maps, thông số, camera, ánh sáng, exposure và phiên bản host.

## 6. Adapter xuất theo phần mềm

- 3ds Max/Corona: tạo MAXScript cho Corona Physical hoặc Legacy. Một số tham số và tên property phụ thuộc phiên bản; script generation đã có test, nhưng chưa chạy trong 3ds Max ở môi trường này.
- 3ds Max/V-Ray: tạo script V-Ray và map dữ liệu hỗ trợ; adapter cảnh báo khi socket/property không tồn tại.
- SketchUp: Ruby script gán Base Color và kích thước texture; xử lý UTF-8/escaping có test. Chưa chạy trong SketchUp.
- D5 Render: đóng gói tên map theo quy tắc PBR và JSON manifest. Manifest không phải file native d5mat; các thông số map scalar, UV, IOR/refraction và Noise có thể phải nhập tay hoặc không được hỗ trợ.
- VRMAT: vẫn là experimental và chưa được xác nhận trong host.

Không coi các gói này là file native đã nghiệm thu nếu chưa mở bằng đúng phần mềm và renderer mục tiêu.

## 7. Portable, hiệu năng và bảo mật

Thư mục Upgrade4K_Portable đã được đồng bộ source Material Studio và runtime path tracer; single-render và batch-render smoke test đều dùng đúng Blender nằm trong portable. Giao diện hiển thị v1.2 và hai nút batch/export đã được căn cùng hàng ở khung desktop. Bản archive ZIP phân phối chưa được dựng lại và máy Windows thứ hai chưa có để kiểm thử. Trước khi phát hành cần thử chạy portable ở đường dẫn khác, Unicode path, sạch database, GPU fallback và card 6 GB thứ hai.

Các endpoint ghi material/render chỉ chấp nhận host/client loopback cùng origin. Upload ảnh được stream theo chunk, giới hạn dung lượng và xác thực ảnh. Download gói có token ngẫu nhiên ngắn hạn. Không mở launcher ngrok ra Internet công khai: tunnel hiện chưa có xác thực người dùng.

## 8. Kiểm tra đã chạy trong lượt hoàn thiện

- GPU realtime: chạy material 21386 trên RTX 3050 6 GB đến 1024/1024 spp; HUD xác nhận đã khử nhiễu, không có lỗi shader. Đây là smoke test cho accumulation/denoise, chưa phải đo similarity 80% so với Cycles.
- Browser-to-Cycles: nút render chạy hai job 2048x2048/256 spp hoàn tất trên RTX 3050 GPU; Blender dùng dưới 3.2 GB VRAM theo lần đo trong lúc render. Preview được chuyển về raster khi render và khôi phục sau job nếu trước đó đã bật.
- Cycles portable: render đơn 256x256/16 spp và batch hai vật liệu 256x256/16 spp đều hoàn tất trên RTX 3050; batch tạo thư mục `Oak Smoke` và `Walnut Smoke`, 2 ảnh thành công, 0 lỗi.
- Material 21386: scale 2.1x đã được lưu theo material. Render với Roughness 0.30/Bump 0.35 cho thấy map bump mạnh rõ; đây là tác động của chính giá trị/map đó, không phải setting dùng để so reference.
- Material 21387: chỉnh Roughness 0.75, Bump 0.00, IOR 1.52; trạng thái được ghi vào material document. Cycles hoàn tất và PNG được kiểm tra trực quan.
- Lỗi realtime do CanvasTexture, xử lý sai sRGB và lỗi scale do DOM control không tồn tại đã được tái hiện rồi sửa; có kiểm thử hồi quy chuyển màu sRGB→linear. Browser chạy lại đạt 256 spp sau sửa.
- Node syntax, kiểm thử màu environment, persistence và preview resource-release đều đạt. Portable Python suite hiện tại: 48 test passed, gồm log sample, tiến độ batch và tên PNG theo vật liệu.
- SHA-256 của backend render, worker Cycles, exporter, app.js, index.html, CSS, runtime path tracer và license trong source trùng với bản portable.

Ảnh render 2K/256 spp từ lần handoff browser mới nhất: material_e40e9e71c2be4011939f28339abd3685.png. File chứng minh nút Cycles hoạt động và preview được khôi phục; không phải ảnh đã được người dùng chấp nhận là khớp reference. Map màu của material 21387 vốn rất tối.

## 9. Cổng nghiệm thu còn lại

1. Chạy script Corona Physical và Legacy trong đúng phiên bản 3ds Max/Corona của người dùng, mở lại material library, kiểm tra graph và render đối chiếu.
2. Xác minh V-Ray, SketchUp và D5 bằng phiên bản host đích; phân loại rõ tính năng native và phần chỉ là hướng dẫn.
3. Kiểm thử browser cancel/retry, hidden tab, device loss, fallback và tải kết quả trên một phiên chạy sạch.
4. Đo peak VRAM và thời gian ở final-quality trên RTX 3050 cùng ít nhất một GPU 6 GB khác.
5. Chạy thư mục portable trên Windows sạch hoặc ổ đĩa khác, kiểm tra launcher, runtime, Unicode paths và fallback GPU.
6. Đối chiếu ảnh user với đúng source maps và đúng scene/camera/light/exposure. Ảnh đính kèm là kết quả hiển thị, không cung cấp đủ dữ liệu để suy ra Bump, Roughness hoặc IOR. Kiểm tra hiện tại cho thấy material 21387 có base map rất tối; material 21386 với Bump 0.35 và scale 2.1x tạo gờ nổi mạnh. Chúng chứng minh các giá trị/map đang tác động đến render, nhưng chưa chứng minh ảnh khớp reference; với target screenshot của người dùng, Roughness 0.75 và Bump 0.00 là bộ thông số gần nhất đã nêu.

