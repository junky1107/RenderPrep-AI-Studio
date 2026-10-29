# Rà soát bổ sung: tương tác Corona, ảnh chuẩn và portable

Ngày: 17/10/2026. Bổ sung/sửa đổi kế hoạch `2026-10-17-material-studio-rendering.md`; các quyết định dưới đây ưu tiên hơn chỗ chưa cập nhật của kế hoạch trước. Mục 3 ghi lại trạng thái trước triển khai; trạng thái hiện tại được cập nhật ở mục 9.

## 1. Yêu cầu đã làm rõ

- Có map màu, bump và noise của từng vật liệu. Người dùng chủ động chỉnh Level/Rough/Bump/IOR, mặc định Noise nối Refraction Amount, có tùy chọn cổng khác. Không thay workflow đó bằng tự sinh toàn bộ PBR từ ảnh màu.
- Giữ đúng ý nghĩa control, input map và cách phối map/scalar của Corona. Noise là node nguồn; cổng đích quyết định tác dụng. Không tự suy Noise = roughness hoặc normal.
- Ảnh mới (cầu gỗ đặt trên sàn gỗ, hậu cảnh tường gỗ) là mục tiêu chất lượng final; realtime cần phản hồi nhanh, có thể hội tụ dần. Chưa biết engine/scene tạo ảnh nên không tuyên bố tái tạo đúng pixel.
- Không dùng upscale đồng thời; Studio được ưu tiên toàn bộ ngân sách GPU khả dụng. Portable phải hoạt động trên máy khác, GPU tối thiểu 6GB và backend/driver tương thích.
- Scale vẫn 2x = vân to gấp đôi.

## 2. Phương pháp kiểm tra và giới hạn

Đọc chuỗi HTML control → handler JS → material state → shader → payload export → generator MAXScript, so bản gốc với portable. Chạy handler nguyên bản trích từ app.js trong Node VM với DOM stub và **MeshPhysicalMaterial thật của three.min.js r128 trong dự án**. Chạy hàm generator Corona trích bằng Python AST với embedded Python, không khởi chạy FastAPI/model AI.

Các kết quả dưới là thực thi handler/generator độc lập, không phải đã thao tác end-to-end trên browser hoặc đã render trong 3ds Max. Việc chấp nhận property, map amount, gamma và kết quả hình ảnh native còn cần test host.

## 3. Bảng tương tác kiểm chứng trước triển khai (baseline)

| Thao tác | Kết quả quan sát | Đánh giá |
|---|---|---|
| Level 0.4 | state 0.4, shader RGB [0.4,0.4,0.4] | Handler có tác dụng; chưa chứng minh cùng năng lượng/baseLevel Corona |
| Roughness 0.75 | state 0.75, shader scalar 0.75 | Có tác dụng; map roughness tự sinh vẫn có thể nhân thêm nên không đồng nghĩa giá trị cuối 0.75 |
| Bump 0, trước đó bumpScale 0.06 | state 0, normalScale [0,0], bumpScale vẫn 0.06 | Handler không cập nhật bumpScale của bump map nguồn; clearcoat-normal cũng cần kiểm tra đồng bộ |
| IOR 0.35 qua viewport | state 0.35, shader ior 2.3333333333333335, reflectivity 1 | Handler gán ior rồi gán reflectivity; setter r128 đổi lại ior. Không chỉ là khác nhãn UI |
| Export cùng IOR 0.35 | MAXScript ghi `m_0.baseIor = 0.35` | Payload không normalize, preview/export lệch. Host sẽ diễn giải/clamp/thất bại ra sao cần kiểm tra native |
| Refraction Amount 0.8 | state 0.8, shader transmission 0 | updateMatAdvParam chỉ xử lý metalness/clearcoat cho preview |
| Clearcoat roughness 0.6 | state 0.6, shader clearcoatRoughness giữ 0 của fixture | Control nâng cao chưa cập nhật shader |
| Đổi cổng Noise sang refraction | state refraction, transmissionMap vẫn null | updateMatNoiseTarget chỉ render lại bảng/toast |
| Đổi cổng Noise toàn cục | HTML gọi handleGlobalNoiseTargetChange; không tìm thấy định nghĩa trong app.js | Cần nối handler và kiểm tra toàn bộ inline event; chưa bấm browser để ghi exception |

Vị trí: `app/static/app.js:4105` (advanced), `:4122` (noise target), `:4142` (four parameters), `:4244` (preview load), `:4478` (export payload), `:4626` (viewport sliders); `app/static/index.html:1149` (global noise).

Luồng tải map: `previewMaterialIn3D` lấy `mat.noise.path` gán làm normalPath, không đọc noise_target. Nếu có noise thì nhánh `else if (bumpPath)` không chạy, nghĩa là khi có đủ cả bump và noise thì bump nguồn không được tải qua nhánh đó. Đồng thời loader BaseColor tự sinh normal/roughness bất đồng bộ, có thể ghi đè normal nguồn; đây là rủi ro thấy trong source, chưa dựng lại mọi thứ tự callback.

Exporter Corona có nhánh refraction/roughness/ior/displacement/opacity, thực sự xuất refractionTexmap theo lựa chọn. Không nên kết luận nó không biết cổng nối. Tuy nhiên có nhiều `try/catch` rỗng, thiếu xác nhận native, và IOR đi nguyên số không khớp shader. Exporter V-Ray hiện gán Noise vào roughness cố định nên không bảo toàn lựa chọn cổng của Corona.

## 4. Điều chỉnh kiến trúc để giữ workflow Corona

1. Lấy Corona material class/version làm reference cho control semantics; thu một gói material mẫu do người dùng xuất gồm maps, scalar values, map amount, UV, IOR mode, color management. Chưa có xác nhận phiên bản 3ds Max/Corona và Physical/Legacy; không tự đoán.
2. MaterialDocument giữ nguyên native settings và graph connections; adapter frontend/Cycles dịch riêng. UI có thể tiếp tục gọi Map 3 là Noise, nhưng runtime phải route đúng destination.
3. Refraction không được loại khỏi v1: Noise nối Refraction Amount phải ảnh hưởng transmission tương ứng, có scalar/map weight đúng quy tắc host. Không coi nó là map độ nhám. Với vật liệu gỗ, không tự ý ngắt kết nối dù tên slot khiến người viết code thấy khác thông lệ.
4. IOR/Disney Specular cần mode rõ ràng; không dùng tuyến tính `1+1.5*x` rồi gọi đó là Corona specular conversion. Không gán cả ior và alias reflectivity xung đột. Dữ liệu normalized cũ cần provenance trước migration.
5. Height bump và normal là hai kiểu khác nhau. Giữ bump nguồn, cho normal riêng khi có; Noise route không làm bump biến mất. Normal RGB đưa vào Corona cần node diễn giải normal tương ứng, không nối tùy tiện như grayscale.
6. Kiểm thử từng parameter và connection bằng fixture đơn giản: map đen, trắng, xám, checker; scalar 0/0.5/1; enable/disable và map amount; đổi từng biến để xem hiệu ứng độc lập trong native Corona và adapter. Với IOR test theo miền/mode thực tế, không áp bộ 0..1 mù quáng.
7. Final có hai yêu cầu khác nhau: **đẹp và vật lý thuyết phục như reference** là mục tiêu hợp lý cho Cycles; **giống chính xác Corona với cùng mọi tham số** cần native Corona hoặc bảng giới hạn được kiểm chứng. Không cam kết cả hai chỉ vì dùng path tracing.

Nguồn: [Corona Physical Material](https://support.chaos.com/hc/en-us/articles/4526293874577-Corona-Physical-Material-3ds-Max), [Corona map workflows](https://support.chaos.com/hc/en-us/articles/24223711659921-How-to-use-different-maps-with-Corona-Physical-Material). Corona có phân biệt IOR/Specular workflow và cách nối normal map; cần kiểm chứng chính xác trên phiên bản người dùng.

## 5. Chuẩn hình ảnh theo ảnh mẫu mới

Ảnh reference không chỉ đẹp ở quả cầu: sàn/tường gỗ tạo ánh sáng hắt màu, độ tương phản vùng tối, phản xạ và cảm giác liên kết. Cần tái dựng **cảnh so sánh riêng**, không chỉ đổi vật liệu trên scene bàn xám hiện tại.

- Scene reference: sphere chạm sàn, tường phía sau, cùng bộ vật liệu nhưng hướng vân/UV riêng cho mỗi vật thể; ánh sáng rộng từ phía phải theo ảnh, có HDRI/fill kiểm soát. Đây là giả thuyết dựng cảnh từ ảnh, không khẳng định thiết lập gốc.
- Có kích thước hình học và kích thước vân thực, camera/crop gần reference; sphere sáng tối theo khối, highlight không lấp mất vân, contact shadow sát chân, GI hắt gỗ giữa các bề mặt.
- Giữ thêm scene studio trung tính để đánh giá vật liệu không bị màu tường/sàn đánh lừa. Hai scene dùng chung material document, không chỉnh âm thầm thông số theo scene để làm ảnh đẹp.
- Realtime: raster khi tương tác, path tracing khi đứng yên. Chất lượng hội tụ có thể tiến gần final với tính năng được hỗ trợ, nhưng không cam kết ảnh sạch 30–60fps trên mọi GPU 6GB.
- Final: Cycles GPU, HDR linear, số mẫu/noise threshold được đo; thử 256/512/1024 spp và 8/12 bounces thay vì cố định 32 passes; raw và denoised phải giữ vân. Bộ thử này là khởi điểm chất lượng, chưa phải thông số đã benchmark.
- Gate trước phát triển rộng: render một vật liệu thực của người dùng ở 848×848/1024×1024 để đối chiếu bố cục reference; đạt chất lượng rồi xác nhận 4K. Nếu sai map/roughness, tăng sample không được coi là biện pháp sửa.
- Người dùng duyệt ảnh cạnh nhau với reference; ghi material graph, camera, lights, exposure, spp, engine/device và thời gian. Không dùng AI upscale hoặc image-to-image để làm đẹp ảnh nghiệm thu vật liệu.

## 6. Portable và ưu tiên tài nguyên

Đã kiểm tra: launcher gốc `Chay_Studio_Portable.bat` chuyển sang `Upgrade4K_Portable`, chạy embedded Python, bind 127.0.0.1:7860. SHA256 của `app/static/app.js` và `app/material_exporter.py` trùng từng file tương ứng trong portable tại lúc kiểm tra. Chưa hash/chứng nhận toàn bộ package hoặc zip.

Portable còn hard-code `D:\Project\Upgrade4k` trong các nút sample/output/folder và fallback exporter. Một số fallback tương đối đã có, nhưng không đủ kết luận mọi nút chạy sau khi chuyển ổ. Cần API trả base/sample/output path thực tế và package script có manifest, tránh sửa code gốc nhưng quên bản portable.

Cấu trúc phát hành đề xuất:

```text
Upgrade4K_Portable/
  app/                     # code và frontend build đã khóa phiên bản
  python_embeded/          # runtime Python sẵn có
  render_runtime/blender/  # Blender Windows x64 standalone đã kiểm thử
  assets/studio/           # HDRI, model, OCIO/LUT nếu dùng, licenses
  sample/                  # material fixtures và ảnh mẫu
  outputs/
  temp/
  manifest.json            # version, hashes, engine/runtime versions
  Chay_AI_4K_Studio.bat
```

- Người dùng cuối không phải cài Node, Python, npm hay mở Blender để bấm render. Bundled runtime có license/notice; không phụ thuộc PATH hoặc thư mục của máy phát triển.
- GPU 6GB là mức dung lượng tối thiểu, **không đủ xác nhận khả năng chạy backend**. Probe GPU vendor/model, driver, WebGPU, Cycles devices. NVIDIA dùng OptiX/CUDA; AMD/Intel phải xác nhận HIP/oneAPI hỗ trợ đúng card/driver. Nếu không hỗ trợ, thông báo cụ thể; không âm thầm đổi CPU rồi gọi là GPU.
- Default ưu tiên chất lượng vật liệu, chọn GPU rời trên máy hybrid; tài nguyên VRAM khả dụng phục vụ scene/materials. Không cần scheduler chia tải phức tạp khi người dùng chỉ chạy một công việc.
- Nếu upscale đã chạy trước đó, giải phóng model còn sống trước Studio. Kiểm tra lại cho thấy startup gọi `get_upscaler()` tạo instance, constructor đặt `model=None`, **không tự nạp weights tại startup**; không suy ra model đang chiếm VRAM chỉ từ status text.
- Cycles final được ưu tiên; frontend tạm dừng path tracing nặng trong lúc final. Cho phép chọn “giữ tương tác” nếu phần cứng đủ, nhưng không bắt buộc để ship v1.
- Không tự giảm độ phân giải texture/số pixel final chỉ để chạy nhanh; nếu thiếu tài nguyên thì báo lựa chọn và giữ đúng metadata. Tối ưu bằng cache/dispose và chỉ giữ scene đang dùng trước.
- Portable gate: chạy offline từ thư mục có dấu/khoảng trắng và ổ khác; máy không có Python/Node/Blender hệ thống; browser có/không WebGPU; một GPU NVIDIA 6GB thực, thêm AMD/Intel nếu tuyên bố hỗ trợ; reload/cancel/restart, không yêu cầu admin, không nhầm server cũ ở port 7860.
- Driver do hệ điều hành/máy đích cung cấp; portable không thể đóng gói một driver GPU dùng cho mọi máy. Ghi bảng phần cứng/driver đã thử trong release notes.

Nguồn GPU: [Blender GPU rendering](https://docs.blender.org/manual/id/5.0/render/cycles/gpu_rendering.html).

## 7. Thứ tự bàn giao đã sửa

1. Sửa contract/tương tác và có bảng test tất cả control/map route; làm rõ Corona version/class/IOR mode.
2. Render thử **một material có đủ map gốc** trong cảnh reference; kiểm chứng tiêu chí hình ảnh trước khi đầu tư toàn UI.
3. Hoàn thiện scale riêng material + realtime progressive đúng semantics.
4. Tích hợp nút final GPU và các trạng thái job, ưu tiên tài nguyên Studio.
5. Export/import native và đóng gói portable có kiểm tra máy sạch.

Các task 2/4/5/6/7 trong kế hoạch chính phải bao gồm các yêu cầu bổ sung này. Ước lượng 14–25 ngày trước chỉ là sơ bộ; độ khớp native Corona và ma trận GPU portable có thể làm tăng phạm vi. Chưa đưa cam kết thời gian mới khi chưa có material reference và benchmark.

## 8. Quyết định mới: cả Physical và Legacy, chỉ IOR

Người dùng đã yêu cầu hỗ trợ cả hai loại và chỉ IOR, không Disney Specular. Quyết định này thay thế phần hỏi/chọn IOR mode và material class ở các mục trước; phiên bản 3ds Max/Corona đích vẫn chưa xác định. Trạng thái triển khai được ghi ở mục 9.

- UI có lựa chọn loại material theo từng vật liệu: **Corona Physical** (mặc định cho vật liệu mới), **Corona Legacy**. Có thể áp dụng hàng loạt bằng thao tác rõ ràng; không đổi các dòng khác khi chỉ chỉnh dòng đang chọn.
- Schema thêm `corona.materialModel: physical | legacy`, `corona.settingsByModel` giữ riêng thông số mỗi model. Import phải nhận diện class thực; không mặc định biến vật liệu Legacy nhập vào thành Physical.
- Chỉ hiển thị IOR thực, ví dụ 1.5; bỏ thang normalized 0..1 đang gắn nhãn IOR. Physical dùng IOR mode, không phụ thuộc default Specular của host. Legacy biểu diễn Fresnel IOR và Refraction IOR riêng khi contract native yêu cầu; control nâng cao có nhãn đầy đủ, không gom hai giá trị khác nhau thành một trường mất dữ liệu.
- UI phản ánh workflow native: Physical mặc định Roughness; Legacy hiển thị Glossiness tại các lobe tương ứng. Khi chuyển đổi roughness/glossiness, adapter công bố phép đảo scalar/map theo contract đã xác nhận; phép đảo không bảo đảm hai BSDF cho ảnh giống nhau.
- Noise giữ connection do người dùng chọn, mặc định Refraction Amount. Bảng cổng được tạo theo model và khả năng host; không tái sử dụng property Physical cho Legacy. Nếu không có cổng tương đương thì báo unsupported và giữ nguồn graph, không tự đổi sang normal/roughness.
- Có adapter riêng `corona_physical.py` và `corona_legacy.py`, một dispatcher theo materialModel. Tên class và property MAXScript phải lấy từ phiên bản native thực tế; không giả định tên hiển thị Corona Legacy Material chính là tên constructor script.
- Khi chuyển model: giữ snapshot cấu hình cũ; lần đầu tạo cấu hình đích từ các trường chuyển được, báo trường không tương đương. Khi quay lại phục hồi cấu hình riêng, không convert qua lại gây mất tham số. Clearcoat/metalness hoặc tính năng khác không có tương đương phải báo rõ; không hứa chuyển lossless.
- Preview và Cycles có adapter theo model, nhận capability warnings. Hai lựa chọn không chỉ đổi tên file export; cũng không được quảng cáo shader Three/Cycles là native Corona.
- Test bổ sung Task 2/3/4/6: default Physical; chọn Legacy theo từng material và persist; scale/graph không mất khi đổi; round-trip Physical→Legacy→Physical giữ snapshot; IOR không bị reflectivity ghi đè; Roughness/Glossiness và map inversion đúng; unsupported slots có cảnh báo; script tạo đúng native class và import/render thật trên host có hỗ trợ.
- Kiểm thử portable bao gồm cả hai model và báo rõ compatibility khi host Corona đích không có class/property cần thiết. Không chứng nhận plugin version chỉ bằng kiểm tra file MAXScript sinh ra.

Theo [Chaos Physical Material](https://support.chaos.com/hc/en-us/articles/4526293874577-Corona-Physical-Material-3ds-Max), Physical thay thế loại Corona Material cũ được gọi là Legacy. Đây là hai loại vật liệu, không phải hai chế độ chất lượng realtime/final.

## 9. Trạng thái sau triển khai MVP

- Đã thêm preview path tracing tiến dần bằng Three.js GPU, không còn mô phỏng 32 pass bằng nhãn trạng thái. Khi tương tác, preview ưu tiên phản hồi; khi dừng, bộ tích lũy path tracing tiếp tục hội tụ.
- Đã thêm nút render cuối bằng Blender 4.5.14 Cycles GPU, chọn độ phân giải/samples, camera, ánh sáng và scene cầu gỗ chạm sàn/tường. Có thể gần chất lượng ảnh tham chiếu hơn preview nhanh, nhưng chưa có nghiệm thu người dùng hoặc đối chiếu scene gốc Corona.
- Đã thêm scale riêng mỗi vật liệu 1.0x–3.0x bước 0.1. Vì người dùng định nghĩa 2x là vân to gấp đôi, exporter điều chỉnh UV tiling theo nghịch đảo hệ số.
- Đã giữ map Base Color, bump/height, normal và Noise tách biệt; Noise mặc định vào Refraction Amount, có lựa chọn cổng. Bump=0 tắt tác động map bump/normal. IOR dùng giá trị IOR; có lựa chọn Physical/Legacy và sinh MAXScript cho hai class. Kiểm thử đã xác nhận payload/script, không xác nhận kết quả hiển thị native.
- Đã kiểm tra map routing bằng fixture, endpoint render local-only, giải phóng model upscaler trước render, camera Y-up, vật liệu chạm sàn và quét/ghi output tương đối từ working directory khác.
- Đã bỏ đường dẫn tuyệt đối của máy phát triển khỏi frontend/exporter; đường dẫn tương đối lấy gốc từ thư mục app. Local storage của output có kèm gốc cài đặt để tự loại đường dẫn cũ sau khi chuyển thư mục.
- Đã chạy Cycles 1024×1024, 96 spp trên RTX 3050 6 GB; các route Noise kiểm thử ở độ phân giải nhỏ. Ảnh gỗ 21334 với Roughness 0.30 và Bump 0.00 có highlight/vân rõ, nhưng sphere còn chiếm nhiều khung hơn ảnh tham chiếu. Đây chỉ là một máy/card thử nghiệm, không chứng nhận các GPU 6 GB khác hoặc hiệu năng realtime mục tiêu.
- Cycles đang xử lý displacement như bump và cảnh báo khi chọn mode displacement; silhouette displacement cần geometry/subdivision phù hợp. Không gọi kết quả này là tương đương Corona.
- Đã xác nhận qua unit/API/HTTP smoke: tài liệu lưu bền có revision; job progress/cancel/result; render Cycles GPU; request material từ Host/Origin không hợp lệ bị chặn. Chi tiết evidence nằm trong [tài liệu nghiệm thu](../../rendering/material-studio-acceptance.md).
- Còn cần kiểm tra: thao tác end-to-end trên browser thực; chạy MAXScript trong đúng phiên bản 3ds Max/Corona; xác nhận V-Ray, SketchUp và D5 native; đo VRAM peak/chất lượng final trên nhiều GPU; test máy sạch/ổ khác/đường dẫn Unicode; nghiệm thu ảnh từ đúng map và lighting của người dùng.
- Bảo mật: app mặc định bind localhost và endpoint render mới giới hạn loopback/cùng origin. `Publish_Online_ngrok.bat` vẫn tạo đường hầm công khai không xác thực; không dùng trên mạng công cộng cho tới khi bổ sung đăng nhập và phân quyền.
