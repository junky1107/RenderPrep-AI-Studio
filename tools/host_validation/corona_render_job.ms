struct AI4KRenderJob (
    materialName, materialId, width, height, passLimit, denoise, outputFile, referenceSceneId,
    cameraPosition, cameraTarget, cameraFov, spherePosition, sphereRadius,
    floorY, floorSize, wallZ, wallWidth, wallHeight, wallCenterY,
    baseboardWidth, baseboardHeight, baseboardDepth, baseboardZ, worldColor,
    lights, materialParams, geometryMaps
)

global ai4kJob = __AI4K_JOB_CONFIG__

fn ai4kLogStage stage percent message =
(
    format "[AI4K_STAGE] % % %\n" stage percent message
)

fn ai4kFail message =
(
    format "[AI4K_FATAL] %\n" message
    throw message
)

fn ai4kSetVerified target propertyName value context =
(
    if not (isProperty target propertyName) then
    (
        ai4kFail ("Unsupported required Corona property " + (propertyName as string) + " on " + context)
    )
    local succeeded = try (setProperty target propertyName value; true) catch (false)
    local actual = try (getProperty target propertyName) catch (undefined)
    if (not succeeded) or (actual == undefined) or (actual != value) then
        ai4kFail ("Corona property readback failed for " + context + "." + (propertyName as string))
    true
)

fn ai4kSetFirstVerified target candidates value context =
(
    for propertyName in candidates do
    (
        if isProperty target propertyName then
        (
            local succeeded = try (setProperty target propertyName value; true) catch (false)
            local actual = try (getProperty target propertyName) catch (undefined)
            if succeeded and actual != undefined and actual == value then return true
        )
    )
    ai4kFail ("No writable property matched for " + context)
)

fn ai4kDisableToneMapping renderer =
(
    local colorMap = try (renderer.colorMap) catch (undefined)
    if colorMap == undefined then ai4kFail "Cannot inspect Corona VFB colorMap settings."
    -- Corona's master switch turns off the tone-mapping stack. Leave internal
    -- linear/sRGB conversion operators alone; disabling those changes encoding.
    ai4kSetVerified colorMap #enabled false "Corona colorMap"
    if colorMap.enabled != false then ai4kFail "Corona tone mapping could not be disabled."
    format "[AI4K_TONE_MAPPING] disabled\n"
    true
)

fn ai4kMakeBitmap mapSpec =
(
    local bitmap = Bitmaptexture()
    bitmap.filename = mapSpec[2]
    local gammaValue = if mapSpec[3] == "srgb" then 2.2 else 1.0
    local sourceBitmap = try (openBitmap mapSpec[2] gamma:gammaValue) catch (undefined)
    if sourceBitmap == undefined then ai4kFail ("Could not load bitmap " + mapSpec[2])
    local assigned = try (bitmap.bitmap = sourceBitmap; true) catch (false)
    local actualGamma = try (bitmap.bitmap.inputGammaValue) catch (try (bitmap.bitmap.gamma) catch (undefined))
    if (not assigned) or actualGamma == undefined or abs(actualGamma - gammaValue) > 0.0001 then
        ai4kFail ("Bitmap input gamma readback failed for " + mapSpec[1])
    bitmap.coords.mapChannel = mapSpec[12]
    local tilingU = mapSpec[5] * mapSpec[10]
    local tilingV = mapSpec[6] * mapSpec[11]
    local angle = mapSpec[7]
    local cosine = cos angle
    local sine = sin angle
    local offsetU = mapSpec[8] - (cosine * tilingU * 0.5 - sine * tilingV * 0.5)
    local offsetV = mapSpec[9] - (sine * tilingU * 0.5 + cosine * tilingV * 0.5)
    bitmap.coords.U_Tiling = tilingU
    bitmap.coords.V_Tiling = tilingV
    bitmap.coords.W_Angle = angle
    bitmap.coords.U_Offset = offsetU
    bitmap.coords.V_Offset = offsetV
    if bitmap.coords.mapChannel != mapSpec[12] or
       abs(bitmap.coords.U_Tiling - tilingU) > 0.0001 or
       abs(bitmap.coords.V_Tiling - tilingV) > 0.0001 or
       abs(bitmap.coords.W_Angle - angle) > 0.0001 or
       abs(bitmap.coords.U_Offset - offsetU) > 0.0001 or
       abs(bitmap.coords.V_Offset - offsetV) > 0.0001 then
        ai4kFail ("Bitmap UV readback failed for " + mapSpec[1])
    bitmap
)

fn ai4kBuildMaterial materialName params surfaceMaps =
(
    local m = CoronaPhysicalMtl name:materialName
    ai4kSetVerified m #baseColor (color 255 255 255) (materialName + " base color multiplier")
    ai4kSetVerified m #baseLevel params[1] (materialName + " base level")
    ai4kSetVerified m #baseRoughness params[2] (materialName + " roughness")
    ai4kSetVerified m #baseIor params[4] (materialName + " IOR")
    ai4kSetVerified m #iorMode 0 (materialName + " IOR workflow")
    ai4kSetVerified m #metalness params[11] (materialName + " metalness")
    ai4kSetVerified m #baseAnisotropy params[12] (materialName + " anisotropy")
    ai4kSetVerified m #baseAnisotropyRotation params[13] (materialName + " anisotropy rotation")
    ai4kSetVerified m #translucencyFraction params[14] (materialName + " translucency")
    ai4kSetVerified m #refractionAmount params[9] (materialName + " refraction amount")
    ai4kSetVerified m #refractionCaustics params[18] (materialName + " refraction caustics")
    ai4kSetVerified m #refractionDispersion params[19] (materialName + " refraction dispersion")
    ai4kSetVerified m #clearcoatAmount params[15] (materialName + " clearcoat amount")
    ai4kSetVerified m #clearcoatRoughness params[16] (materialName + " clearcoat roughness")
    ai4kSetVerified m #clearcoatIor params[17] (materialName + " clearcoat IOR")
    ai4kSetVerified m #opacityLevel params[10] (materialName + " opacity")
    ai4kSetVerified m #thinShell params[20] (materialName + " thin shell")
    local baseMap = undefined
    local heightMap = undefined
    local normalMap = undefined
    local noiseMap = undefined
    for mapSpec in surfaceMaps do
    (
        local bitmap = ai4kMakeBitmap mapSpec
        case mapSpec[1] of
        (
            "base_color": baseMap = bitmap
            "height": heightMap = bitmap
            "normal": normalMap = bitmap
            "noise": noiseMap = bitmap
        )
    )
    if baseMap != undefined do
    (
        ai4kSetVerified m #baseTexmap baseMap (materialName + " base color map")
        ai4kSetVerified m #baseMapAmount 100.0 (materialName + " base color map amount")
        ai4kSetVerified m #baseTexmapOn true (materialName + " base color map enable")
    )
    local bumpNode = undefined
    if normalMap != undefined then
    (
        local normalNode = CoronaNormal()
        ai4kSetVerified normalNode #normalMap normalMap (materialName + " normal map")
        ai4kSetFirstVerified normalNode #(#strengthMult, #strength, #normalStrength, #normal_strength) params[5] (materialName + " normal strength")
        ai4kSetFirstVerified normalNode #(#addGammaToInput, #addGamma, #add_gamma) false (materialName + " normal input gamma")
        local normalSpec = for item in surfaceMaps where item[1] == "normal" collect item
        if normalSpec.count > 0 then
        (
            if normalSpec[1][4] == "directx" then
                ai4kSetFirstVerified normalNode #(#flipGreen, #flipgreen, #flip_green) true (materialName + " normal convention")
            else if normalSpec[1][4] == "opengl" then
                ai4kSetFirstVerified normalNode #(#flipGreen, #flipgreen, #flip_green) false (materialName + " normal convention")
        )
        if heightMap != undefined do
        (
            normalNode.additionalBump = heightMap
            ai4kSetFirstVerified normalNode #(#additionalBumpAmount, #additionalBumpStrength, #bumpAmount, #bumpStrength) params[6] (materialName + " height amount")
        )
        bumpNode = normalNode
    )
    else if heightMap != undefined then
    (
        bumpNode = heightMap
    )
    if bumpNode != undefined do
    (
        ai4kSetVerified m #baseBumpTexmap bumpNode (materialName + " bump map")
        ai4kSetVerified m #baseBumpMapAmount (params[3] * (if normalMap == undefined then params[6] else 1.0)) (materialName + " bump amount")
        ai4kSetVerified m #baseBumpTexmapOn true (materialName + " bump map enable")
    )
    if noiseMap != undefined and params[21] != "none" do
    (
        local scalarNoise = noiseMap
        local noiseSpec = for item in surfaceMaps where item[1] == "noise" collect item
        if noiseSpec.count > 0 and noiseSpec[1][13] == "normal" do
        (
            local colorCorrect = CoronaColorCorrect()
            ai4kSetVerified colorCorrect #inputTexmap noiseMap (materialName + " noise input")
            ai4kSetVerified colorCorrect #saturation -1.0 (materialName + " noise luminance")
            scalarNoise = colorCorrect
        )
        case params[21] of
        (
            "refraction":
            (
                ai4kSetVerified m #refractionAmountTexmap scalarNoise (materialName + " noise to refraction")
                ai4kSetVerified m #refractionAmountTexmapOn true (materialName + " refraction map enable")
            )
            "roughness":
            (
                ai4kSetVerified m #baseRoughnessTexmap scalarNoise (materialName + " noise to roughness")
                ai4kSetVerified m #baseRoughnessTexmapOn true (materialName + " roughness map enable")
            )
            "ior":
            (
                ai4kSetVerified m #baseIorTexmap scalarNoise (materialName + " noise to IOR")
                ai4kSetVerified m #baseIorTexmapOn true (materialName + " IOR map enable")
            )
            "displacement":
            (
                ai4kSetVerified m #displacementTexmap scalarNoise (materialName + " noise to displacement")
                ai4kSetVerified m #displacementTexmapOn true (materialName + " displacement map enable")
            )
            "opacity":
            (
                ai4kSetVerified m #opacityTexmap scalarNoise (materialName + " noise to opacity")
                ai4kSetVerified m #opacityTexmapOn true (materialName + " opacity map enable")
            )
        )
    )
    m
)

fn ai4kMakeAreaLight lightSpec =
(
    local light = Target_Area()
    light.name = "AI4K_" + lightSpec[1]
    ai4kSetVerified light #type #Target_Rectangle (light.name + " shape")
    light.pos = point3 lightSpec[2][1] lightSpec[2][2] lightSpec[2][3]
    if not (isProperty light #target) then ai4kFail (light.name + " has no target node.")
    local targetPosition = point3 lightSpec[3][1] lightSpec[3][2] lightSpec[3][3]
    light.target.pos = targetPosition
    if distance light.target.pos targetPosition > 0.0001 then ai4kFail (light.name + " target position readback failed.")
    ai4kSetVerified light #intensityType 0 (light.name + " intensity units")
    ai4kSetVerified light #flux lightSpec[4] (light.name + " luminous flux")
    ai4kSetVerified light #width lightSpec[5] (light.name + " width")
    ai4kSetVerified light #length lightSpec[5] (light.name + " length")
    ai4kSetVerified light #color (color (lightSpec[6][1] * 255.0) (lightSpec[6][2] * 255.0) (lightSpec[6][3] * 255.0)) (light.name + " color")
    light
)

try
(
    ai4kLogStage "preparing" 3 "Resetting isolated 3ds Max scene"
    resetMaxFile #noPrompt
    units.SystemType = #Meters
    units.DisplayType = #Metric
    units.MetricType = #Meters
    if units.SystemType != #Meters then ai4kFail "Could not establish meter system units."
    local coronaRenderer = try (CoronaRenderer()) catch (undefined)
    if coronaRenderer == undefined then ai4kFail "Corona Renderer is not loaded in 3ds Max."
    renderers.current = coronaRenderer
    try (CoronaRenderer.CoronaFp.resetSettings()) catch ()
    ai4kDisableToneMapping renderers.current
    ai4kSetVerified renderers.current #progressive_passLimit ai4kJob.passLimit "Corona pass limit"
    ai4kSetVerified renderers.current #denoise_filterType (if ai4kJob.denoise then 2 else 0) "Corona denoiser"
    renderWidth = ai4kJob.width
    renderHeight = ai4kJob.height
    environmentColor = color (ai4kJob.worldColor[1] * 255.0) (ai4kJob.worldColor[2] * 255.0) (ai4kJob.worldColor[3] * 255.0)

    ai4kLogStage "preparing" 8 "Creating Corona materials and geometry"
    local sphereMaterial = ai4kBuildMaterial (ai4kJob.materialName + " | sphere") ai4kJob.materialParams ai4kJob.geometryMaps[1]
    local floorMaterial = ai4kBuildMaterial (ai4kJob.materialName + " | floor") ai4kJob.materialParams ai4kJob.geometryMaps[2]
    local wallMaterial = ai4kBuildMaterial (ai4kJob.materialName + " | wall") ai4kJob.materialParams ai4kJob.geometryMaps[3]

    local floor = plane name:"AI4K_Floor" width:ai4kJob.floorSize length:ai4kJob.floorSize widthsegs:1 lengthsegs:1
    floor.pos = point3 0 0 ai4kJob.floorY
    floor.material = floorMaterial
    local wall = plane name:"AI4K_Wall" width:ai4kJob.wallWidth length:ai4kJob.wallHeight widthsegs:1 lengthsegs:1
    rotate wall (angleaxis 90 [1,0,0])
    wall.pos = point3 0 (-ai4kJob.wallZ) ai4kJob.wallCenterY
    wall.material = wallMaterial
    if ai4kJob.baseboardHeight > 0.0 and ai4kJob.baseboardWidth > 0.0 then
    (
        local baseboard = box name:"AI4K_Baseboard" width:ai4kJob.baseboardWidth length:ai4kJob.baseboardDepth height:ai4kJob.baseboardHeight
        baseboard.pos = point3 0 (-ai4kJob.baseboardZ) (ai4kJob.floorY + ai4kJob.baseboardHeight * 0.5)
        baseboard.material = wallMaterial
    )
    local sphereObject = sphere name:"AI4K_MaterialPreview" radius:ai4kJob.sphereRadius segments:64 smooth:true
    sphereObject.pos = point3 ai4kJob.spherePosition[1] ai4kJob.spherePosition[2] ai4kJob.spherePosition[3]
    sphereObject.material = sphereMaterial
    for lightSpec in ai4kJob.lights do ai4kMakeAreaLight lightSpec

    local camera = TargetCamera name:"AI4K_Camera"
    camera.pos = point3 ai4kJob.cameraPosition[1] ai4kJob.cameraPosition[2] ai4kJob.cameraPosition[3]
    camera.target.pos = point3 ai4kJob.cameraTarget[1] ai4kJob.cameraTarget[2] ai4kJob.cameraTarget[3]
    camera.fov = ai4kJob.cameraFov
    if isProperty camera #fov and abs(camera.fov - ai4kJob.cameraFov) > 0.001 then ai4kFail "Camera FOV readback failed."
    renderSceneDialog.close()

    ai4kLogStage "rendering" 12 "Starting native Corona render"
    render camera:camera outputFile:ai4kJob.outputFile vfb:off
    if not doesFileExist ai4kJob.outputFile then ai4kFail "Corona did not save the requested output image."
    if renderers.current.colorMap.enabled != false then ai4kFail "Corona tone mapping became enabled during rendering."
    format "[AI4K_RENDER_COMPLETE] engine=corona_max tone_mapping=disabled scene=%\n" ai4kJob.referenceSceneId
)
catch
(
    format "[AI4K_FATAL] %\n" (getCurrentException())
)
