-- Run this in 3ds Max after executing the generated Corona/V-Ray .ms file.
-- It only reads the saved .mat libraries and writes a text report beside this script.
(
    local scriptPath = getSourceFileName()
    local scriptDir = if scriptPath != undefined then (getFilenamePath scriptPath) else maxFilePath
    if scriptDir == "" do scriptDir = sysInfo.tempdir + "\\"
    local reportPath = scriptDir + "material_host_roundtrip.txt"
    local report = createFile reportPath
    format "3ds Max version: %\n" (maxVersion()) to:report
    format "Corona version: %\n" (try (renderers.currentVersion) catch ("not available")) to:report
    format "\n" to:report

    fn ai4kWriteMaterialProperties report material propertyNames =
    (
        format "Material: % | class: %\n" material.name (classOf material) to:report
        for propertyName in propertyNames do
        (
            if isProperty material propertyName then
            (
                local value = try (getProperty material propertyName) catch ("read failed")
                format "  % = %\n" propertyName value to:report
            )
            else format "  % = MISSING\n" propertyName to:report
        )
    )

    local libraries = #(
        #("Corona", scriptDir + "Thu_Vien_Corona_AI4K.mat", #(#baseLevel, #baseRoughness, #baseIor, #levelDiffuse, #reflectGlossiness, #fresnelIor)),
        #("V-Ray", scriptDir + "Thu_Vien_VRay_AI4K.mat", #(#diffuse, #reflect_glossiness, #reflection_glossiness, #fresnel_ior, #reflection_ior, #bump_amount, #metalness))
    )
    for entry in libraries do
    (
        format "[%] library: %\n" entry[1] entry[2] to:report
        if doesFileExist entry[2] then
        (
            local library = try (loadTempMaterialLibrary entry[2]) catch (undefined)
            if library == undefined then format "  IMPORT FAILED\n" to:report
            else
            (
                format "  Imported % material(s)\n" library.count to:report
                for material in library do ai4kWriteMaterialProperties report material entry[3]
            )
        )
        else format "  LIBRARY FILE MISSING\n" to:report
        format "\n" to:report
    )
    close report
    format "Material host round-trip report: %\n" reportPath
)
