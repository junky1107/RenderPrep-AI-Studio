// RenderPrep AI Studio v1.0 — Complete Bilingual EN | VI Engine (Default: English)
// Translates static DOM, <option> elements, placeholders, tooltips, AND dynamic JS-rendered UI.
(function () {
  "use strict";

  const STORAGE_KEY = "renderprep_lang";

  const TEXT_PAIRS = [
    // ---- Startup & Header ----
    ["Đang Khởi Tạo Môi Trường AI Độc Lập...", "Initializing Offline AI Runtime..."],
    ["Đang nạp nhân AI PyTorch & kiểm tra GPU RTX...", "Loading ONNX DirectML Engine & Detecting GPU..."],
    ["Hệ thống AI đã sẵn sàng! Đang vào Studio...", "AI Engine Ready! Opening Studio..."],
    ["Hệ thống AI đã nạp hoàn tất! Đang mở Studio...", "AI Engine Ready! Opening Studio..."],
    ["Giao diện Studio sẽ tự động sẵn sàng ngay khi nạp xong mô hình và VRAM. Vui lòng không đóng cửa sổ này!", "Studio will open automatically once the AI runtime is ready. Please keep this window open."],
    ["Lưu tại:", "Output:"],
    ["📂 Mở", "📂 Open"],
    ["Đang kiểm tra phần cứng...", "Detecting hardware..."],

    // ---- Navigation & Upscale ----
    ["Nâng Cấp Ảnh Đơn", "AI Upscale"],
    ["Xử Lý Hàng Loạt (Batch)", "Batch Upscale"],
    ["Crop & Downsize Chuẩn Mẫu", "Crop & Downsize"],
    ["Chuẩn Màu", "Color-Safe"],
    ["Xóa Dấu Góc & Vật Thể", "Smart Eraser"],
    ["Studio Vật Liệu 3D", "3D Material Studio"],
    ["Lịch Sử Xuất Ảnh 4K", "Output Gallery"],
    ["1. Mô Hình AI Siêu Phân Giải", "1. AI Super-Resolution Model"],
    ["Khúc Xạ Thủy Tinh & Pha Lê", "Glass & Specular Enhancement"],
    ["2. Chế Độ Bảo Toàn Màu Sắc", "2. Color Preservation Mode"],
    ["3. Độ Phân Giải Mục Tiêu", "3. Target Resolution"],
    ["Gấp 8 Lần", "8× Size"],
    ["Gấp 4 Lần", "4× Size"],
    ["Gấp 2 Lần", "2× Size"],
    ["Định dạng ảnh xuất:", "Output format:"],
    ["PNG (Lossless - Nét nhất)", "PNG (Lossless)"],
    ["JPG (Chất lượng 98%)", "JPG (98% Quality)"],
    ["WebP (Tối ưu dung lượng)", "WebP (Compact)"],
    ["BẮT ĐẦU NÂNG CẤP 4K", "START AI UPSCALE"],
    ["Kéo & Thả Ảnh Vào Đây", "Drag & Drop Image Here"],
    ["hoặc", "or"],
    ["nhấn để duyệt ảnh từ máy tính", "click to browse from your PC"],
    ["Đổi Ảnh", "Change Image"],
    ["Mở Thư Mục outputs", "Open Output Folder"],
    ["Tải Về Trình Duyệt", "Download Image"],
    ["AI đang phân giải chi tiết 4K...", "AI is upscaling fine details..."],
    ["Thuật toán YCbCr đang khóa màu sắc", "YCbCr chroma-lock preserving original colors"],
    ["Đang chuẩn bị... 0%", "Preparing... 0%"],
    ["Ảnh Gốc", "Original"],
    ["Ảnh AI 4K Siêu Nét", "AI Upscaled"],
    ["Độ Phân Giải Mới", "Output Resolution"],
    ["Độ Bảo Toàn Màu", "Color Fidelity"],
    ["Thời Gian Xử Lý", "Processing Time"],
    ["Dung Lượng File", "File Size"],
    ["Ảnh 4K đã lưu sẵn trên ổ cứng tại:", "Saved directly to disk at:"],
    ["Sao Chép Đường Dẫn", "Copy Path"],
    ["Đang chờ", "Queued"],
    ["Đang xử lý...", "Processing..."],
    ["Hoàn thành 4K ✓", "Completed ✓"],

    // ---- Crop & Downsize Studio (100% coverage) ----
    ["Cắt vuông 1:1 tâm (-crop) & Giảm dung lượng giữ nguyên 100% độ phân giải (-downsize) • Khóa màu ICC", "1:1 center crop (-crop) & lossless-resolution file size reduction (-downsize) • ICC Color Lock"],
    ["Thả Ảnh Trực Tiếp (1 hoặc Nhiều Ảnh)", "Direct Drop (Single or Multi)"],
    ["Cả Thư Mục (Batch Folder)", "Full Folder (Batch Tree)"],
    ["Tự Động", "Auto"],
    ["Kiểu Cắt Ảnh (-crop)", "Crop Mode (-crop)"],
    ["Vuông 1:1 Tâm", "1:1 Center Square"],
    ["Chuẩn Sample (Mặc định)", "Standard (Default)"],
    ["Tỉ Lệ Gốc", "Original Ratio"],
    ["Giữ Nguyên W:H", "Keep W:H"],
    ["Vuông Đỉnh (Top)", "Top Square"],
    ["Căn Trên", "Align Top"],
    ["Vuông Đáy (Bottom)", "Bottom Square"],
    ["Căn Dưới", "Align Bottom"],
    ["Khung Ngang 16:9", "16:9 Widescreen"],
    ["Toàn Cảnh", "Landscape"],
    ["Khung 4:3 / 3:2", "4:3 / 3:2 Classic"],
    ["Chuẩn Ảnh Chụp", "Photo Frame"],
    ["Mức Giảm Dung Lượng (-downsize)", "Downsize Level (-downsize)"],
    ["100% Giữ W×H", "100% Keep W×H"],
    ["Chuẩn Mẫu Q8", "Balanced Q8"],
    ["Giảm ~40% dung lượng", "~40% smaller"],
    ["Nét Tối Đa Q10", "Max Quality Q10"],
    ["Giảm ~15-20%", "~15-20% smaller"],
    ["Tiết Kiệm Q7", "Compact Q7"],
    ["Giảm ~60%", "~60% smaller"],
    ["Quy Tắc Đổi Tên Đầu Ra", "Output Naming Rule"],
    ["3 File / Ảnh", "3 Files / Image"],
    ["Rút Gọn 5 Chữ Số Đầu", "Short 5-Digit ID"],
    ["Quy Tắc Rút Gọn 5 Số (Mặc Định)", "5-Digit Short ID Rule (Default)"],
    ["Giữ Nguyên Tên Gốc", "Keep Original Name"],
    ["Quy Tắc Giữ Nguyên Tên Gốc", "Keep Original Filename Rule"],
    ["[tên-gốc]-fullresolution / crop / downsize", "[original-name]-fullresolution / crop / downsize"],
    ["Chuẩn Màu Tuyệt Đối (Zero Drift)", "Zero Color Drift Guaranteed"],
    ["Chroma 4:4:4 • Giữ 100% Profile Màu ICC gốc • DPI 72 không đổi", "Chroma 4:4:4 • Preserves 100% original ICC Profile • Original DPI"],
    ["Thư Mục Lưu Output", "Output Folder"],
    ["Mặc Định", "Default"],
    ["Duyệt", "Browse"],
    ["Tự động xuất 3 file:", "Auto-exports 3 files:"],
    ["BẮT ĐẦU CROP & DOWNSIZE", "START CROP & DOWNSIZE"],
    ["Kéo & Thả Một Hoặc Nhiều Ảnh Vào Đây", "Drag & Drop One or Multiple Images Here"],
    ["nhấn để duyệt file ảnh từ máy tính (chọn được nhiều ảnh)", "click to browse images (multi-select supported)"],
    ["Hỗ Trợ Thả 1 Hoặc Nhiều Ảnh", "Single or Multi-File"],
    ["⚡ Dùng Thử Ảnh Mẫu Sample (MELAMINE S6)", "⚡ Try Sample Image (MELAMINE S6)"],
    ["📁 Hoặc Quét Cả Thư Mục (Folder Cây Thư Mục)", "📁 Or Scan Full Folder Tree"],
    ["0 Ảnh", "0 Images"],
    ["Danh sách ảnh sẵn sàng chuyển đổi", "Images ready to convert"],
    ["Mỗi ảnh sẽ được tự động xuất đủ 3 file chuẩn (-fullresolution, -crop, -downsize)", "Each image automatically outputs 3 files (-fullresolution, -crop, -downsize)"],
    ["+ Thêm Ảnh", "+ Add Images"],
    ["🗑️ Xóa Hết", "🗑️ Clear All"],
    ["Nhấn hoặc kéo thả thêm ảnh vào đây để bổ sung...", "Click or drag more images here to add..."],
    ["Xuất Đủ 3 File Hoàn Tất ✓", "All 3 Files Exported ✓"],
    ["Đổi Ảnh / Chọn Thêm", "Change / Add Images"],
    ["Mở outputs", "Open Outputs"],
    ["Tải Trọn Bộ ZIP (3 File)", "Download All ZIP (3 Files)"],
    ["DANH SÁCH ẢNH ĐÃ XỬ LÝ:", "PROCESSED IMAGES:"],
    ["(Bấm chọn từng ảnh để xem chi tiết 3 Card kết quả bên dưới)", "(Click any image to inspect its 3 outputs below)"],
    ["File 1: ẢNH GỐC FULLRES", "File 1: ORIGINAL FULLRES"],
    ["Ảnh Gốc 100% Không Đổi", "100% Untouched Original"],
    ["🔍 Xem Lớn", "🔍 Zoom"],
    ["Tải File Gốc (-fullresolution)", "Download Fullres"],
    ["File 2: CROP VUÔNG 1:1", "File 2: CROPPED"],
    ["Tải File Crop (-crop.jpg)", "Download Crop"],
    ["File 3: DOWNSIZE", "File 3: DOWNSIZED"],
    ["100% Nguyên Độ Phân Giải", "100% Original Resolution"],
    ["Tải File Downsize (-downsize.jpg)", "Download Downsize"],
    ["Độ phân giải:", "Resolution:"],
    ["Giữ Nguyên 100%", "100% Preserved"],
    ["Sắc độ:", "Chroma:"],
    ["Chroma 4:4:4 (Chuẩn ICC)", "Chroma 4:4:4 (ICC Locked)"],
    ["Quy tắc tên:", "Naming:"],
    ["Rút gọn 5 số (ID-bitmap)", "5-Digit Short ID"],
    ["Thời gian:", "Elapsed:"],
    ["Xử Lý Hàng Loạt Toàn Bộ Thư Mục & Nhận Diện Thư Mục Con", "Batch Folder Processing with Subfolder Tree Preservation"],
    ["Cách 1: Chọn Thư Mục Trực Tiếp", "Option 1: Browse Local Folder"],
    ["Chọn thư mục chứa ảnh từ máy tính (tự động nhận diện cả cây thư mục con):", "Pick a folder from your PC (automatically detects nested subfolders):"],
    ["Chọn Folder Trên Máy Tính", "Browse Folder on PC"],
    ["Cách 2: Nhập Đường Dẫn Thư Mục Ổ Đĩa", "Option 2: Enter Disk Folder Path"],
    ["Đọc trực tiếp ổ đĩa siêu tốc và quét sâu tất cả folder con:", "Direct high-speed disk scan across all subfolders:"],
    ["🔍 Quét Thư Mục", "🔍 Scan Folder"],
    ["Điền Mẫu: MELAMINE S6", "Fill Sample: MELAMINE S6"],
    ["Điền: inputs/", "Fill: inputs/"],
    ["Tìm thấy:", "Found:"],
    ["Chưa quét", "Not scanned"],
    ["Lưới", "Grid"],
    ["Chi Tiết", "Details"],
    ["📂 Lọc Theo Thư Mục Con:", "📂 Filter by Subfolder:"],
    ["Tên Tệp Ảnh Gốc", "Original Filename"],
    ["Thư Mục Con", "Subfolder"],
    ["Dung Lượng", "Size"],
    ["Đầu Ra Sẽ Tạo (Bộ 3 File)", "Planned 3-File Output"],
    ["Đang Chuyển Đổi Hàng Loạt...", "Batch Converting..."],
    ["Tự động tạo cây thư mục con và xuất 3 file vào thư mục outputs/", "Recreating subfolder tree and exporting 3 files into outputs/"],
    ["Ảnh Gốc", "Source"],
    ["Trạng Thái", "Status"],
    ["Đã Hoàn Tất Chuyển Đổi Toàn Bộ Ảnh Thành Công!", "Batch Conversion Completed Successfully!"],
    ["📂 Mở Thư Mục Này", "📂 Open Output Folder"],
    ["Chuyển Đổi Thư Mục Khác", "Convert Another Folder"],
    ["Đang xử lý Crop & Downsize...", "Processing Crop & Downsize..."],

    // ---- Smart Eraser / Inpaint Studio ----
    ["🖌️ Ảnh Đơn (Cọ Tô & Chọn Góc)", "🖌️ Single Image (Brush & Corner)"],
    ["⚡ Xóa Dấu Góc Hàng Loạt (Batch)", "⚡ Batch Eraser (Drag Box & Brush)"],
    ["Đang kiểm tra Big-LaMa...", "Checking Big-LaMa ONNX..."],
    ["⬇️ Tải Big-LaMa (~196MB)", "⬇️ Download Big-LaMa (~198MB)"],
    ["2. Cách Chọn Vùng Cần Xóa", "2. Selection Mode"],
    ["🖌️ Tô Cọ", "🖌️ Brush"],
    ["📐 Chọn Góc", "📐 Corner Box"],
    ["➕ Kết Hợp", "➕ Combined"],
    ["Cỡ Cọ Tô (Phím [ / ])", "Brush Size ([ / ])"],
    ["Khung Chọn Nhanh 4 Góc", "Quick 4-Corner Preset"],
    ["↖ Trên-Trái", "↖ Top-Left"],
    ["↗ Trên-Phải", "↗ Top-Right"],
    ["↙ Dưới-Trái", "↙ Bottom-Left"],
    ["↘ Dưới-Phải", "↘ Bottom-Right"],
    ["Chiều Rộng Vùng Góc", "Box Width"],
    ["Chiều Cao Vùng Góc", "Box Height"],
    ["Lề Ngang", "Margin X"],
    ["Lề Dọc", "Margin Y"],
    ["Hình dạng khung:", "Box shape:"],
    ["Chữ Nhật (Khuyên dùng)", "Rectangle (Recommended)"],
    ["Bo Tròn Oval", "Rounded Ellipse"],
    ["📌 Áp Khung Góc Vào Mặt Nạ Cọ Để Sửa Thêm", "📌 Stamp Corner Box onto Brush Mask"],
    ["✨ Xóa & Dựng Lại Ảnh", "✨ Erase & Reconstruct"],
    ["🚀 Xóa Dấu Góc Hàng Loạt", "🚀 Run Batch Eraser"],
    ["Kéo Thả Ảnh Cần Xóa Dấu Góc / Vật Thể Vào Đây", "Drag & Drop Image to Erase Objects or Corner Artifacts"],
    ["Hỗ trợ PNG, JPG, WEBP — hoặc dán trực tiếp từ clipboard bằng", "Supports PNG, JPG, WEBP — or paste from clipboard with"],
    ["📂 Chọn Ảnh Từ Máy Tính", "📂 Browse Image"],
    ["🖌️ Cọ Tô", "🖌️ Brush"],
    ["🧽 Tẩy", "🧽 Eraser"],
    ["↩ Hoàn Tác", "↩ Undo"],
    ["🗑️ Xóa Mask", "🗑️ Clear Mask"],
    ["👁️ Hiện Mask", "👁️ Show Mask"],
    ["📂 Đổi Ảnh", "📂 Change Image"],
    ["Vùng xóa góc", "Corner area"],
    ["Big-LaMa AI đang dựng lại vùng ảnh...", "Big-LaMa AI is reconstructing the masked region..."],
    ["⇔ So Sánh Trượt", "⇔ Compare Slider"],
    ["🖼️ Chỉ Xem Ảnh Đã Xóa", "🖼️ Result Only"],
    ["↩ Quay Lại Tô Lại", "↩ Edit Mask Again"],
    ["TRƯỚC", "BEFORE"],
    ["SAU KHI XÓA", "AFTER"],
    ["Thanh kéo so sánh Trước / Sau:", "Before / After comparison slider:"],
    ["⬇️ Tải Ảnh Đã Xóa", "⬇️ Download Result"],
    ["🔁 Dùng Kết Quả Này Xóa Tiếp", "🔁 Erase Another Area"],
    ["🚀 Gửi Sang Nâng Cấp 4K", "🚀 Send to AI Upscale"],
    ["📂 Mở Thư Mục Lưu", "📂 Open Output Folder"],
    ["Chọn Nhiều Ảnh AI Cùng Bị Dính Dấu Ở 1 Góc Cố Định", "Select Multiple Images to Erase the Same Region in Batch"],
    ["Chỉnh vị trí & kích thước khung góc ở cột bên trái, kiểm tra trực tiếp trên ảnh mẫu bên dưới rồi chạy hàng loạt.", "Drag a box directly or brush-paint on the sample image below, verify alignment, then run batch."],
    ["📂 Chọn Nhiều Ảnh", "📂 Select Images"],
    ["🗑️ Xóa Hàng Đợi", "🗑️ Clear Queue"],
    ["📁 Mở Thư Mục Lưu", "📁 Open Folder"],
    ["⬜ Kéo Khung", "⬜ Drag Box"],
    ["📦 Hiện Khung", "📦 Show Box"],
    ["🗑️ Xóa Cọ", "🗑️ Clear Brush"],
    ["Kéo để di chuyển", "Drag to move"],
    ["Chưa chọn ảnh nào. Nhấn nút bên trên hoặc kéo thả nhiều ảnh AI vào đây.", "No images selected yet. Click above or drag & drop multiple images here."],

    // ---- 3D Material Studio (100% coverage) ----
    ["STUDIO VẬT LIỆU 3D ĐA PHẦN MỀM", "MULTI-RENDERER 3D MATERIAL STUDIO"],
    ["Ghép đa kênh Base Color, Bump, Noise/Refraction • Kéo 1 script tạo thư viện 3ds Max, SketchUp & D5 Render", "Combine Base Color, Bump, Normal & Noise maps • 1-click export scripts for 3ds Max, SketchUp & D5 Render"],
    ["📂 Duyệt", "📂 Browse"],
    ["⚡ Quét Tất Cả (sample/)", "⚡ Scan All (sample/)"],
    ["Mẫu: 21386", "Sample: 21386"],
    ["Mẫu: 21387", "Sample: 21387"],
    ["Thư mục: outputs/", "Folder: outputs/"],
    ["ĐẦU RA CẦN XUẤT:", "EXPORT TARGETS:"],
    ["Chọn phần mềm mục tiêu", "Choose target 3D software"],
    ["Cổng Nối Map 3:", "Map 3 Slot:"],
    ["🔌 Refraction Amount (Mặc định)", "🔌 Refraction Amount (Default)"],
    ["🔌 Base Roughness (Độ nhám)", "🔌 Base Roughness"],
    ["🔌 Base IOR / Fresnel IOR", "🔌 Base IOR / Fresnel IOR"],
    ["🔌 Displacement (Lồi lõm)", "🔌 Displacement"],
    ["🔌 Opacity (Độ trong)", "🔌 Opacity"],
    ["❌ Không nối", "❌ Unlinked"],
    ["Hàng Loạt:", "Batch Params:"],
    ["⚡ Áp Dụng Cho Tất Cả", "⚡ Apply to All"],
    ["⚙️ Nâng Cao Hàng Loạt ▼", "⚙️ Batch Advanced ▼"],
    ["⚙️ Nâng Cao Hàng Loạt ▲", "⚙️ Batch Advanced ▲"],
    ["⚙️ Cài Đặt Thông Số Nâng Cao Hàng Loạt (Áp dụng cho toàn bộ vật liệu trong danh sách)", "⚙️ Global Advanced Parameters (Applied to all listed materials)"],
    ["✕ Đóng", "✕ Close"],
    ["Đóng Cửa Sổ", "Close Window"],
    ["Wood (Gỗ Melamine/MDF)", "Wood (Melamine/MDF)"],
    ["Plastic (Nhựa)", "Plastic"],
    ["Glass (Kính)", "Glass"],
    ["Metal (Kim loại)", "Metal"],
    ["Non-metal (Phi kim 0.0)", "Non-metal (0.0)"],
    ["Metal (Kim loại 1.0)", "Metal (1.0)"],
    ["💾 Áp Dụng Thông Số Nâng Cao Này Cho TẤT CẢ Vật Liệu", "💾 Apply Advanced Parameters to ALL Materials"],
    ["Chọn tất cả (", "Select all ("],
    ["🏷️ Bump dùng chung:", "🏷️ Shared Bump:"],
    ["💡 Click dòng để xem 3D • Click ô ảnh để phóng to & đổi ảnh", "💡 Click row for 3D preview • Click thumbnail to zoom or replace map"],
    ["Mã Số", "ID"],
    ["Tên Vật Liệu Đầu Ra (Tự Sinh / Sửa Riêng)", "Output Material Name (Auto / Editable)"],
    ["Màu Gốc", "Color"],
    ["Cổng Nối Map 3", "Map 3 Slot"],
    ["Chi Tiết", "Details"],
    ["Soi 3D", "3D View"],
    ["Trống", "Empty"],
    ["Chưa quét vật liệu nào. Nhập đường dẫn thư mục và nhấn", "No materials scanned yet. Enter a folder path and click"],
    ["Quét Thư Mục", "Scan Folder"],
    ["ở trên.", "above."],
    ["Mẫu", "Mesh"],
    ["Quả cầu", "Sphere"],
    ["Vỏ vòng 21006", "Product Ring"],
    ["Vân", "Scale"],
    ["Cảnh", "Scene"],
    ["Gỗ • ánh sáng sản phẩm", "Wood • Product Light"],
    ["Gỗ • đối chiếu Corona", "Wood • Corona Reference"],
    ["Góc phòng (cũ)", "Room Corner (Legacy)"],
    ["Nét", "Quality"],
    ["Nhanh", "Fast"],
    ["Cân bằng", "Balanced"],
    ["Chi tiết", "Detailed"],
    ["Render vật liệu đang xem • Cycles GPU", "Render Active Material • Cycles GPU"],
    ["Engine render final", "Final Render Engine"],
    ["Đang kiểm tra engine render…", "Checking render engine…"],
    ["Độ phân giải", "Resolution"],
    ["Tỉ lệ ảnh", "Aspect Ratio"],
    ["Tùy chỉnh", "Custom"],
    ["Rộng", "Width"],
    ["Cao", "Height"],
    ["Độ sâu ảnh", "Bit Depth"],
    ["8-bit • xem/chia sẻ", "8-bit • Preview/Share"],
    ["16-bit • hậu kỳ", "16-bit • Post-Production"],
    ["Khử nhiễu", "Denoise"],
    ["Ánh sáng, màu ảnh, UV và bump", "Lighting, Color, UV & Bump"],
    ["Đèn chính • W", "Key Light • W"],
    ["Đèn chính • đường kính m", "Key Light • Size (m)"],
    ["Đèn bù • W", "Fill Light • W"],
    ["Đèn bù • đường kính m", "Fill Light • Size (m)"],
    ["Đèn viền • W", "Rim Light • W"],
    ["Đèn viền • đường kính m", "Rim Light • Size (m)"],
    ["Góc đèn • độ", "Light Angle • deg"],
    ["Standard • tắt tone mapping", "Standard • No Tone Mapping"],
    ["Độ tương phản", "Contrast Look"],
    ["Cơ bản", "Base Contrast"],
    ["Trung bình cao", "Medium High Contrast"],
    ["Không áp look", "None"],
    ["Phòng • lặp U", "Room • Repeat U"],
    ["Phòng • lặp V", "Room • Repeat V"],
    ["Đèn chính • màu", "Key Light • Color"],
    ["Đèn bù • màu", "Fill Light • Color"],
    ["Đèn viền • màu", "Rim Light • Color"],
    ["World • màu", "World • Color"],
    ["Vật liệu đang chọn", "Active Material"],
    ["Kết nối map bề mặt", "Surface Map Mode"],
    ["Không dùng Bump / Normal", "Flat (No Bump / Normal)"],
    ["Chỉ dùng Height / Bump", "Height / Bump Only"],
    ["Chỉ dùng Normal", "Normal Only"],
    ["Kết hợp Height + Normal", "Combined Height + Normal"],
    ["UV đang chỉnh", "Active UV Target"],
    ["UV chung", "Global UV"],
    ["UV riêng cho map này", "Per-map UV override"],
    ["Lặp UV • U", "UV Tiling • U"],
    ["Lặp UV • V", "UV Tiling • V"],
    ["Xoay vân • độ", "UV Rotation • deg"],
    ["Tâm vùng ảnh • U", "Crop Center • U"],
    ["Tâm vùng ảnh • V", "Crop Center • V"],
    ["Kích thước vùng • U", "Crop Size • U"],
    ["Kích thước vùng • V", "Crop Size • V"],
    ["Kênh UV", "UV Channel"],
    ["Áp dụng vân dài • 21006", "Apply Long Grain • 21006"],
    ["Độ cao bump • mm", "Bump Distance • mm"],
    ["Khôi phục preset ánh sáng", "Reset Lighting Preset"],
    ["Đặt lại UV & bump", "Reset UV & Bump"],
    ["Render vật liệu", "Start Render"],
    ["GPU path tracing • Cycles preview chất lượng cao khi dừng chỉnh", "GPU path tracing • High-quality Cycles preview when idle"],
    ["Đang tải phòng 3D & vật liệu...", "Loading 3D studio & material..."],
    ["Đang chuẩn bị render...", "Preparing render..."],
    ["Hủy render", "Cancel Render"],
    ["⚠ Giá trị dưới 1 ít gặp với điện môi", "⚠ IOR below 1 is uncommon for dielectrics"],
    ["☀️ Nắng Cửa Sổ:", "☀️ Window Light:"],
    ["◀ Trái", "◀ Left"],
    ["Phải ▶", "Right ▶"],
    ["Phải (75°)", "Right (75°)"],
    ["Đang Soi:", "Active:"],
    ["Vật liệu gỗ", "Wood Material"],
    ["Bàn:", "Table:"],
    ["Xám Matte", "Matte Gray"],
    ["Chế độ:", "Engine:"],
    ["Thư Mục Lưu Xuất:", "Export Folder:"],
    ["📂 Mở Thư Mục", "📂 Open Folder"],
    ["Sẽ xuất:", "Selected:"],
    ["0 vật liệu", "0 materials"],
    ["• Định dạng:", "• Target:"],
    ["🎞 RENDER HÀNG LOẠT", "🎞 BATCH RENDER"],
    ["XUẤT THƯ VIỆN VẬT LIỆU", "EXPORT MATERIAL LIBRARY"],
    ["📦 Tải Master ZIP", "📦 Download Master ZIP"],

    // ---- Output Gallery & Modals ----
    ["Thư Viện Ảnh 4K Đã Xuất", "Exported Image Gallery"],
    ["Các ảnh được lưu trữ trực tiếp trong thư mục", "Exported images are saved locally inside"],
    ["trên máy tính của bạn", "on your computer"],
    ["Làm Mới Danh Sách", "Refresh Gallery"],
    ["Đang tải danh sách ảnh 4K...", "Loading exported images..."],
    ["Chưa có ảnh 4K nào được tạo. Hãy nâng cấp ảnh đầu tiên!", "No exported images yet. Process your first image to see it here!"],
    ["Tải Về", "Download"],
    ["MÀU GỐC", "BASE COLOR"],
    ["📂 Chọn Lại Ảnh Này", "📂 Replace This Map"],
    ["Đang nạp ảnh gốc full-res...", "Loading full-resolution image..."],
    ["⏳ Sẵn sàng xóa vùng chọn", "⏳ Ready to erase"],
    ["📁 Chọn Thư Mục", "📁 Select Folder"],
    ["📂 Chọn Thư Mục", "📂 Select Folder"],
  ];

  // Dynamic phrase regex rules (for counts & interpolated labels like "2 vật liệu", "Trái (45°)")
  const DYNAMIC_EN_RULES = [
    [/^(\d+)\s+vật liệu$/i, "$1 materials"],
    [/^(\d+)\s+Ảnh$/i, "$1 Images"],
    [/^📂\s*(\d+)\s+thư mục con$/i, "📂 $1 subfolders"],
    [/^Phải\s*\(([^)]+)\)$/i, "Right ($1)"],
    [/^Trái\s*\(([^)]+)\)$/i, "Left ($1)"],
    [/^Vật liệu:\s*(.+)$/i, "Material: $1"],
    [/^Đang xử lý\s+(\d+)\s+ảnh bằng\s+(.+)\.\.\.$/i, "Processing $1 images with $2..."],
    [/^Ảnh\s+(\d+\/\d+):\s*(.+)$/i, "Image $1: $2"],
  ];

  const viToEn = new Map();
  const enToVi = new Map();
  TEXT_PAIRS.forEach(([vi, en]) => {
    viToEn.set(vi.trim(), en);
    enToVi.set(en.trim(), vi);
  });

  const trackedNodes = new WeakMap();
  let currentLang = "en";
  let isApplying = false;

  function translateNode(node, targetLang) {
    const parent = node.parentElement;
    if (!parent || parent.tagName === "SCRIPT" || parent.tagName === "STYLE") return;
    const raw = node.nodeValue;
    const trimmed = raw ? raw.trim() : "";
    if (!trimmed) return;

    let record = trackedNodes.get(node);
    if (!record) {
      if (viToEn.has(trimmed)) {
        record = { vi: trimmed, en: viToEn.get(trimmed), lead: raw.match(/^\s*/)[0], trail: raw.match(/\s*$/)[0] };
        trackedNodes.set(node, record);
      } else if (enToVi.has(trimmed)) {
        record = { vi: enToVi.get(trimmed), en: trimmed, lead: raw.match(/^\s*/)[0], trail: raw.match(/\s*$/)[0] };
        trackedNodes.set(node, record);
      } else if (targetLang === "en") {
        for (const [re, rep] of DYNAMIC_EN_RULES) {
          if (re.test(trimmed)) {
            const enVal = trimmed.replace(re, rep);
            record = { vi: trimmed, en: enVal, lead: raw.match(/^\s*/)[0], trail: raw.match(/\s*$/)[0] };
            trackedNodes.set(node, record);
            break;
          }
        }
      }
    }
    if (record) {
      const nextText = targetLang === "vi" ? record.vi : record.en;
      const nextFull = record.lead + nextText + record.trail;
      if (node.nodeValue !== nextFull) {
        node.nodeValue = nextFull;
      }
    }
  }

  function translateTree(root, targetLang) {
    if (!root) return;
    isApplying = true;
    try {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        translateNode(node, targetLang);
      }

      root.querySelectorAll("[data-i18n-en][data-i18n-vi]").forEach((el) => {
        const next = el.getAttribute(targetLang === "vi" ? "data-i18n-vi" : "data-i18n-en");
        if (next !== null && el.textContent !== next) el.textContent = next;
      });

      // Translate common input placeholders cleanly
      root.querySelectorAll("input[placeholder]").forEach((inp) => {
        const phEn = inp.getAttribute("data-i18n-placeholder-en");
        const phVi = inp.getAttribute("data-i18n-placeholder-vi");
        if (phEn && phVi) {
          inp.setAttribute("placeholder", targetLang === "vi" ? phVi : phEn);
          return;
        }
        const ph = inp.getAttribute("placeholder") || "";
        if (!inp.dataset.origPh) inp.dataset.origPh = ph;
        if (targetLang === "en") {
          if (ph.includes("đường dẫn") || ph.includes("Đường dẫn")) {
            inp.setAttribute("placeholder", "Enter folder path...");
          }
        } else if (inp.dataset.origPh) {
          inp.setAttribute("placeholder", inp.dataset.origPh);
        }
      });
    } finally {
      isApplying = false;
    }
  }

  function updateToggleButtons(lang) {
    const btnEn = document.getElementById("btnLangEn");
    const btnVi = document.getElementById("btnLangVi");
    if (btnEn) btnEn.setAttribute("aria-pressed", String(lang === "en"));
    if (btnVi) btnVi.setAttribute("aria-pressed", String(lang === "vi"));
  }

  function setAppLanguage(lang) {
    const normalized = lang === "vi" ? "vi" : "en";
    currentLang = normalized;
    try {
      localStorage.setItem(STORAGE_KEY, normalized);
    } catch (_) {}
    document.documentElement.lang = normalized;
    updateToggleButtons(normalized);
    translateTree(document.body, normalized);
    document.title = normalized === "vi"
      ? "RenderPrep AI Studio v1.0 — Nâng Cấp 4K/8K, Xóa Vật Thể & Vật Liệu 3D"
      : "RenderPrep AI Studio v1.0 — Offline 4K/8K, Smart Eraser & 3D Materials";
    window.dispatchEvent(new CustomEvent("renderprep:langchange", { detail: { lang: normalized } }));
  }

  let observerScheduled = false;
  function installDynamicObserver() {
    if (typeof MutationObserver === "undefined" || !document.body) return;
    const obs = new MutationObserver(() => {
      if (isApplying || observerScheduled) return;
      observerScheduled = true;
      requestAnimationFrame(() => {
        observerScheduled = false;
        translateTree(document.body, currentLang);
      });
    });
    obs.observe(document.body, { childList: true, subtree: true, characterData: false });
  }

  function initAppI18n() {
    let saved = "en";
    try {
      const stored = localStorage.getItem(STORAGE_KEY);
      if (stored === "vi" || stored === "en") saved = stored;
    } catch (_) {}
    setAppLanguage(saved);
    installDynamicObserver();
  }

  function openAboutModal() {
    const modal = document.getElementById("aboutStudioModal");
    if (modal) modal.style.display = "flex";
  }

  function closeAboutModal() {
    const modal = document.getElementById("aboutStudioModal");
    if (modal) modal.style.display = "none";
  }

  window.setAppLanguage = setAppLanguage;
  window.getAppLanguage = () => currentLang;
  window.t = (en, vi) => (currentLang === "vi" ? vi : en);
  window.initAppI18n = initAppI18n;
  window.openAboutModal = openAboutModal;
  window.closeAboutModal = closeAboutModal;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAppI18n);
  } else {
    initAppI18n();
  }
})();
