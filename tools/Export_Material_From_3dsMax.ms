-- ==============================================================================
-- 3DS MAX MATERIAL EXPORTER TOOL (AI 4K STUDIO FORMAT)
-- Tác giả: AI 4K Image Upscaler & 3D Material Studio
-- Mô tả: Xuất ngược vật liệu từ 3ds Max (VRayMtl / CoronaPhysicalMtl) thành gói
--       thư mục độc lập chuẩn (textures/, script V-Ray, script Corona, material.json)
-- ==============================================================================

(
    clearListener()
    format "---------------------------------------------------------\\n"
    format ">>> Đang khởi động Công cụ Xuất Vật Liệu AI 4K Studio...\\n"

    -- 1. Xác định vật liệu cần xuất (ưu tiên vật thể đang chọn, hoặc Slot 1)
    local curMat = undefined
    if (selection.count > 0 and $.material != undefined) then (
        curMat = $.material
        format ">>> Đã nhận diện vật liệu từ vật thể đang chọn: %\\n" curMat.name
    ) else if (meditMaterials != undefined and meditMaterials.count > 0 and meditMaterials[1] != undefined) then (
        curMat = meditMaterials[1]
        format ">>> Đã nhận diện vật liệu từ Slot 1 trong Material Editor: %\\n" curMat.name
    )

    if (curMat == undefined) then (
        messageBox ("KHÔNG TÌM THẤY VẬT LIỆU!\\n\\n" + \
                    "Vui lòng thực hiện một trong hai cách:\\n" + \
                    "1. Chọn 1 vật thể 3D đã được gán vật liệu trong khung nhìn.\\n" + \
                    "2. Hoặc để vật liệu cần xuất vào Slot 1 trong bảng Material Editor (M).") \
                    title:"Lỗi Chọn Vật Liệu" beep:true
    ) else (
        -- Trích xuất thông tin
        local matName = curMat.name
        if matName == "" or matName == undefined do matName = "Exported_Material"
        
        -- Chuẩn hóa tên an toàn
        local cleanName = ""
        for i = 1 to matName.count do (
            local c = matName[i]
            if (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or (c >= "0" and c <= "9") or c == "_" or c == "-" then
                cleanName += c
            else
                cleanName += "_"
        )
        if cleanName == "" do cleanName = "Material_3D"

        local texPath = ""
        local tilingU = 1.0
        local tilingV = 1.0
        local rotation = 0.0
        local roughness = 0.35
        local ior = 1.52
        local metalness = 0.0
        local bumpAmount = 0.3
        local rendererFound = "Generic"

        -- A. Kiểm tra nếu là VRayMtl
        if (isProperty curMat #texmap_diffuse and curMat.texmap_diffuse != undefined) then (
            rendererFound = "VRayMtl"
            local bmap = curMat.texmap_diffuse
            if (isProperty bmap #fileName) do texPath = bmap.fileName
            if (isProperty bmap #coords) do (
                tilingU = bmap.coords.U_Tiling
                tilingV = bmap.coords.V_Tiling
                rotation = bmap.coords.W_angle
            )
            if (isProperty curMat #useRoughness and curMat.useRoughness) then (
                if (isProperty curMat #reflection_roughness) do roughness = curMat.reflection_roughness
            ) else (
                if (isProperty curMat #reflection_glossiness) do roughness = 1.0 - curMat.reflection_glossiness
            )
            if (isProperty curMat #reflection_ior) do ior = curMat.reflection_ior
            if (isProperty curMat #reflection_metalness) do metalness = curMat.reflection_metalness
            if (isProperty curMat #texmap_bump_multiplier) do bumpAmount = curMat.texmap_bump_multiplier / 100.0
        )
        -- B. Kiểm tra nếu là CoronaPhysicalMtl
        else if (isProperty curMat #baseTexmap and curMat.baseTexmap != undefined) then (
            rendererFound = "CoronaPhysicalMtl"
            local bmap = curMat.baseTexmap
            if (isProperty bmap #fileName) do texPath = bmap.fileName
            if (isProperty bmap #coords) do (
                tilingU = bmap.coords.U_Tiling
                tilingV = bmap.coords.V_Tiling
                rotation = bmap.coords.W_angle
            )
            if (isProperty curMat #baseRoughness) do roughness = curMat.baseRoughness
            if (isProperty curMat #baseIor) do ior = curMat.baseIor
            if (isProperty curMat #metalness) do metalness = curMat.metalness
            if (isProperty curMat #baseBumpTexmapAmount) do bumpAmount = curMat.baseBumpTexmapAmount
        )
        -- C. Kiểm tra nếu là Standard Material hoặc map khuếch tán khác
        else if (isProperty curMat #diffuseMap and curMat.diffuseMap != undefined) then (
            rendererFound = "Standard"
            local bmap = curMat.diffuseMap
            if (isProperty bmap #fileName) do texPath = bmap.fileName
            if (isProperty bmap #coords) do (
                tilingU = bmap.coords.U_Tiling
                tilingV = bmap.coords.V_Tiling
                rotation = bmap.coords.W_angle
            )
        )

        format ">>> Loại vật liệu phát hiện: %\\n" rendererFound
        format ">>> Đường dẫn Texture: %\\n" texPath
        format ">>> Thông số: Roughness=%, IOR=%, Metalness=%, Tiling=[%, %]\\n" roughness ior metalness tilingU tilingV

        -- Hỏi thư mục lưu
        local targetDir = getSavePath caption:"Chọn thư mục xuất gói vật liệu (VD: D:\\Project\\Upgrade4k\\outputs):"
        if (targetDir != undefined and targetDir != "") then (
            local pkgDir = targetDir + "\\" + cleanName + "_Both_3dsMax"
            makeDir pkgDir all:true
            local texDir = pkgDir + "\\textures"
            makeDir texDir all:true

            local texFileName = cleanName + "_diffuse.jpg"
            if (texPath != "" and doesFileExist texPath) then (
                texFileName = filenameFromPath texPath
                local destTex = texDir + "\\" + texFileName
                copyFile texPath destTex
                format ">>> Đã sao chép texture sang: %\\n" destTex
            ) else (
                format "[!] Cảnh báo: Vật liệu không có Bitmaptexture hoặc tệp ảnh không tồn tại.\\n"
            )

            -- 1. Ghi tệp create_vray_material.ms
            local vrayFile = pkgDir + "\\create_vray_material.ms"
            local fsVray = createFile vrayFile
            format "-- ========================================================\\n" to:fsVray
            format "-- TỰ ĐỘNG TẠO VẬT LIỆU V-RAY (VRayMtl) CHO 3DS MAX\\n" to:fsVray
            format "-- Được xuất từ 3ds Max bằng AI 4K Studio Exporter\\n" to:fsVray
            format "-- ========================================================\\n(\\n" to:fsVray
            format "    local scriptDir = getFilenamePath (getSourceFileName())\\n" to:fsVray
            format "    if (scriptDir == \"\" or scriptDir == undefined) do scriptDir = maxFilePath\\n" to:fsVray
            format "    if (VRayMtl == undefined) then (\\n" to:fsVray
            format "        messageBox \"Lỗi: 3ds Max chưa cài đặt plugin Chaos V-Ray!\" title:\"Lỗi V-Ray\" beep:true\\n" to:fsVray
            format "    ) else (\\n" to:fsVray
            format "        local m = VRayMtl name:\"%\"\\n" cleanName to:fsVray
            format "        local texFullPath = scriptDir + \"textures\\\\\\\\%\"\\n" texFileName to:fsVray
            format "        if (doesFileExist texFullPath) do (\\n" to:fsVray
            format "            local bmap = Bitmaptexture fileName:texFullPath\\n" to:fsVray
            format "            bmap.name = \"%_Diffuse_Map\"\\n" cleanName to:fsVray
            format "            bmap.coords.U_Tiling = %\\n" tilingU to:fsVray
            format "            bmap.coords.V_Tiling = %\\n" tilingV to:fsVray
            format "            bmap.coords.W_angle = %\\n" rotation to:fsVray
            format "            m.texmap_diffuse = bmap\\n" to:fsVray
            format "            m.texmap_diffuse_on = true\\n" to:fsVray
            format "        )\\n" to:fsVray
            format "        m.diffuse = color 255 255 255\\n" to:fsVray
            format "        m.useRoughness = true\\n" to:fsVray
            format "        m.reflection_roughness = %\\n" roughness to:fsVray
            format "        m.reflection_ior = %\\n" ior to:fsVray
            format "        try ( m.reflection_metalness = % ) catch ()\\n" metalness to:fsVray
            format "        local matLibFile = scriptDir + \"%_VRay.mat\"\\n" cleanName to:fsVray
            format "        local lib = materialLibrary()\\n" to:fsVray
            format "        append lib m\\n" to:fsVray
            format "        saveTempMaterialLibrary lib matLibFile\\n" to:fsVray
            format "        if (meditMaterials.count > 0) do meditMaterials[1] = m\\n" to:fsVray
            format "        messageBox (\"Đã tái tạo vật liệu V-Ray thành công!\\nLưu tại: \" + matLibFile) title:\"V-Ray Sẵn Sàng\" beep:false\\n" to:fsVray
            format "    )\\n)\\n" to:fsVray
            close fsVray

            -- 2. Ghi tệp create_corona_material.ms
            local coronaFile = pkgDir + "\\create_corona_material.ms"
            local fsCorona = createFile coronaFile
            format "-- ========================================================\\n" to:fsCorona
            format "-- TỰ ĐỘNG TẠO VẬT LIỆU CORONA (CoronaPhysicalMtl) CHO 3DS MAX\\n" to:fsCorona
            format "-- Được xuất từ 3ds Max bằng AI 4K Studio Exporter\\n" to:fsCorona
            format "-- ========================================================\\n(\\n" to:fsCorona
            format "    local scriptDir = getFilenamePath (getSourceFileName())\\n" to:fsCorona
            format "    if (scriptDir == \"\" or scriptDir == undefined) do scriptDir = maxFilePath\\n" to:fsCorona
            format "    if (CoronaPhysicalMtl == undefined) then (\\n" to:fsCorona
            format "        messageBox \"Lỗi: 3ds Max chưa cài đặt Chaos Corona!\" title:\"Lỗi Corona\" beep:true\\n" to:fsCorona
            format "    ) else (\\n" to:fsCorona
            format "        local m = CoronaPhysicalMtl name:\"%\"\\n" cleanName to:fsCorona
            format "        local texFullPath = scriptDir + \"textures\\\\\\\\%\"\\n" texFileName to:fsCorona
            format "        if (doesFileExist texFullPath) do (\\n" to:fsCorona
            format "            local bmap = Bitmaptexture fileName:texFullPath\\n" to:fsCorona
            format "            bmap.name = \"%_BaseColor_Map\"\\n" cleanName to:fsCorona
            format "            bmap.coords.U_Tiling = %\\n" tilingU to:fsCorona
            format "            bmap.coords.V_Tiling = %\\n" tilingV to:fsCorona
            format "            bmap.coords.W_angle = %\\n" rotation to:fsCorona
            format "            m.baseTexmap = bmap\\n" to:fsCorona
            format "            m.baseTexmapOn = true\\n" to:fsCorona
            format "        )\\n" to:fsCorona
            format "        m.baseColor = color 255 255 255\\n" to:fsCorona
            format "        m.baseRoughness = %\\n" roughness to:fsCorona
            format "        m.baseIor = %\\n" ior to:fsCorona
            format "        m.metalness = %\\n" metalness to:fsCorona
            format "        local matLibFile = scriptDir + \"%_Corona.mat\"\\n" cleanName to:fsCorona
            format "        local lib = materialLibrary()\\n" to:fsCorona
            format "        append lib m\\n" to:fsCorona
            format "        saveTempMaterialLibrary lib matLibFile\\n" to:fsCorona
            format "        if (meditMaterials.count > 0) do meditMaterials[1] = m\\n" to:fsCorona
            format "        messageBox (\"Đã tái tạo vật liệu Corona thành công!\\nLưu tại: \" + matLibFile) title:\"Corona Sẵn Sàng\" beep:false\\n" to:fsCorona
            format "    )\\n)\\n" to:fsCorona
            close fsCorona

            -- 3. Ghi tệp cấu hình material.json
            local jsonFile = pkgDir + "\\material.json"
            local fsJson = createFile jsonFile
            format "{\\n" to:fsJson
            format "  \"schemaVersion\": 1,\\n" to:fsJson
            format "  \"name\": \"%\",\\n" cleanName to:fsJson
            format "  \"textures\": {\\n" to:fsJson
            format "    \"baseColor\": \"textures/%\"\\n" texFileName to:fsJson
            format "  },\\n" to:fsJson
            format "  \"uv\": {\\n" to:fsJson
            format "    \"tilingU\": %,\\n" tilingU to:fsJson
            format "    \"tilingV\": %,\\n" tilingV to:fsJson
            format "    \"rotationDegrees\": %\\n" rotation to:fsJson
            format "  },\\n" to:fsJson
            format "  \"core\": {\\n" to:fsJson
            format "    \"workflow\": \"roughness\",\\n" to:fsJson
            format "    \"roughness\": %,\\n" roughness to:fsJson
            format "    \"glossiness\": %,\\n" (1.0 - roughness) to:fsJson
            format "    \"metalness\": %,\\n" metalness to:fsJson
            format "    \"ior\": %,\\n" ior to:fsJson
            format "    \"bumpAmount\": %\\n" bumpAmount to:fsJson
            format "  },\\n" to:fsJson
            format "  \"rendererTargets\": [\"VRayMtl\", \"CoronaPhysicalMtl\"]\\n" to:fsJson
            format "}\\n" to:fsJson
            close fsJson

            -- 4. Ghi README.txt
            local readmeFile = pkgDir + "\\README.txt"
            local fsReadme = createFile readmeFile
            format "================================================================================\\n" to:fsReadme
            format "GÓI VẬT LIỆU 3DS MAX — %\\n" cleanName to:fsReadme
            format "Xuất ngược tự động từ 3ds Max sang định dạng AI 4K Studio\\n" to:fsReadme
            format "================================================================================\\n\\n" to:fsReadme
            format "1. ĐỂ SỬ DỤNG TRÊN MÁY KHÁC HOẶC SCENE KHÁC:\\n" to:fsReadme
            format "   - Kéo create_vray_material.ms vào 3ds Max nếu dùng V-Ray.\\n" to:fsReadme
            format "   - Kéo create_corona_material.ms vào 3ds Max nếu dùng Corona.\\n\\n" to:fsReadme
            format "2. ĐỂ NẠP LẠI VÀO AI 4K STUDIO (WEB APP):\\n" to:fsReadme
            format "   - Nạp file texture trong thư mục textures/ vào web app để preview 3D thời gian thực.\\n" to:fsReadme
            close fsReadme

            format ">>> XUẤT THÀNH CÔNG VÀO: %\\n" pkgDir

            messageBox ("XUẤT GÓI VẬT LIỆU THÀNH CÔNG!\\n\\n" + \
                        "• Vật liệu: " + cleanName + " (" + rendererFound + ")\\n" + \
                        "• Thư mục đã tạo:\\n" + pkgDir + "\\n\\n" + \
                        "Đã bao gồm đầy đủ textures/, script V-Ray, script Corona và material.json.") \
                        title:"AI 4K Studio — Xuất Gói Thành Công" beep:false

            -- Mở ngay thư mục vừa xuất
            ShellLaunch "explorer.exe" ("/select,\"" + vrayFile + "\"")
        )
    )
)
