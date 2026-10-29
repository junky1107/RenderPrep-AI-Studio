# Wood Product v1 render validation

Ngày kiểm chứng: 2026-10-21  
Mẫu: `sample/21006`  
Runtime: Blender Cycles 4.5.14 LTS, NVIDIA GeForce RTX 3050

## Kết quả

Đã thêm preset `wood_product_v1` và dùng nó để render final riêng tại `Upgrade4K_Portable/outputs/material_renders/sample/21006/21006-render-3dsmax-quality-v1.png`. Ảnh có kích thước 2048×2048, RGB 16-bit, 512 samples, denoise bật. Render kết thúc không có warning; sidecar ghi lại cấu hình, phiên bản engine, hash texture và snapshot.

Ảnh A/B 1024×1024/64 samples dùng cùng camera, geometry và maps, chỉ thay preset lighting rồi bump distance:

| Trường hợp | Mean luminance sphere | Wall | Floor | Clipped sphere pixels |
|---|---:|---:|---:|---:|
| `01-legacy-baseline` | 0.19605 | 0.15837 | 0.12000 | 0% |
| `02-product-lighting` | 0.16281 | 0.07995 | 0.09702 | 0% |
| `03-product-lighting-bump` | 0.16287 | 0.08003 | 0.09705 | 0% |
| `04-product-default` | 0.16287 | 0.08003 | 0.09705 | 0% |

Luminance lấy từ PNG qua chuyển đổi sRGB sang linear, trong các ROI cố định của sphere, wall và floor. Nó hỗ trợ so sánh sáng tối; đánh giá highlight và cảm giác vật liệu vẫn cần xem ảnh. Preset mới giảm mean luminance sphere khoảng 17%, wall khoảng 49%, floor khoảng 19% so với baseline. Không có clipping trên vùng sphere. Đổi bump distance 0.8→0.4 mm hầu như không đổi luminance, như kỳ vọng; thay đổi này tác động độ nổi bề mặt.

## Bộ mặc định

- Key: 700 W, disk 2.5 m; fill: 50 W, disk 3.6 m; rim: tắt.
- Ba nguồn sáng dùng màu linear trắng; góc 75°.
- World color linear `[0.18, 0.18, 0.18]`, strength 0.20.
- AgX, `AgX - Medium High Contrast`, exposure 0 EV.
- Room texture repeat U=5, V=3. Material texture U=1, V=1, rotation 0°.
- Material 21006: level 1, roughness 0.4, bump 0.5, bump distance 0.4 mm, IOR 1.52, metalness 0.
- Final: 2048², 512 samples, denoise, PNG 16-bit.

Các điều khiển ánh sáng, world, màu ảnh, room UV, material UV và bump distance/amount có trong panel “Thiết lập render”. Scene settings hiện lưu localStorage theo preset; UV/bump lưu cùng material document. Render job chụp snapshot nên thay đổi control sau khi gửi job không làm đổi job đang chạy. Material cũ chưa có bump distance vẫn dùng 0.8 mm; preset mới chỉ gán 0.4 mm cho material mới.

## Phạm vi so sánh

Ảnh Corona có mesh sản phẩm, hốc logo và chữ KES mà fixture `21006` không chứa. Fixture chỉ có ảnh texture gỗ diffuse và height map; render dùng sphere và room của preset sản phẩm. Vì vậy A/B xác nhận chất lượng ánh sáng, UV và surface response của renderer này, không thể tái tạo logo hoặc khẳng định khớp pixel với scene Corona. Không thay đổi texture nguồn hay giảm Base Level để làm tối ảnh.

Kiểm tra thêm hai material 21386 và 21387; một mẫu có cả height map và normal map. Chạy UV probe ở U=2, V=0.5, rotation=30° và room repeat 4×2. Không có vật liệu trung tính riêng trong bộ kiểm chứng này. Sweep ảnh riêng cho exposure ±0.5 EV và key size 1.5/2.5/3.5 m không chạy vì ảnh mặc định không quá sáng và highlight không có clipping; các control exposure/key size đã đi qua validation và render snapshot tests. Tác động trực quan của exposure chưa được đo bằng cặp render A/B riêng.

## Artefact và kiểm thử

- [Ảnh A/B tổng hợp](../../outputs/material_renders/render_quality_checks/21006/contact-sheet.png)
- [Manifest so sánh và số đo](../../outputs/material_renders/render_quality_checks/21006/comparison.json)
- [Render final portable](../../Upgrade4K_Portable/outputs/material_renders/sample/21006/21006-render-3dsmax-quality-v1.png)
- [Metadata final portable](../../Upgrade4K_Portable/outputs/material_renders/sample/21006/21006-render-3dsmax-quality-v1.render.json)
- [UV probe](../../Upgrade4K_Portable/outputs/material_renders/render_quality_checks/21006-uv-probe/21006-uv-probe.png)

Kiểm tra hoàn tất:

- `Upgrade4K_Portable/python_embeded/python.exe -m unittest discover -s tests -p 'test_*.py' -v` — 102 tests PASS.
- `node --test tests/*.test.js` — 6 tests PASS.
- So sánh SHA-256: 35 file trong `app/` và `tools/material_pathtracer_entry.js` giống source/portable.
- PNG final xác minh trực tiếp từ IHDR: 2048×2048, bit depth 16, RGB; metadata không chứa đường dẫn máy cục bộ.
- UI controller và render flow được kiểm thử tự động. Chưa ghi nhận phiên kiểm tra thao tác bằng trình duyệt.
