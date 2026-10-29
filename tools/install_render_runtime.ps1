$ErrorActionPreference = "Stop"

$workspaceRoot = Split-Path -Parent $PSScriptRoot
$portableCandidate = Join-Path $workspaceRoot "Upgrade4K_Portable"
$portableRoot = if (Test-Path -LiteralPath (Join-Path $portableCandidate "app")) { $portableCandidate } else { $workspaceRoot }
$runtimeRoot = Join-Path $portableRoot "render_runtime"
$target = Join-Path $runtimeRoot "blender-4.5.14-windows-x64"
$executable = Join-Path $target "blender.exe"
$archiveName = "blender-4.5.14-windows-x64.zip"
$checksumName = "blender-4.5.14.sha256"
$officialBase = "https://download.blender.org/release/Blender4.5"
$mirrorBase = "https://mirrors.zju.edu.cn/blender/release/Blender4.5"
$alternateMirrorBase = "https://mirrors.aliyun.com/blender/release/Blender4.5"

if (Test-Path -LiteralPath $executable -PathType Leaf) {
    Write-Host "Blender Cycles runtime already installed: $executable"
    exit 0
}

New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
$downloadRoot = Join-Path ([IO.Path]::GetTempPath()) ("upgrade4k-blender-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $downloadRoot | Out-Null
$archivePath = Join-Path $downloadRoot $archiveName
$checksumPath = Join-Path $downloadRoot $checksumName
$stagePath = Join-Path $downloadRoot "extract"
New-Item -ItemType Directory -Path $stagePath | Out-Null

$downloaded = $false
foreach ($baseUrl in @($officialBase, $mirrorBase, $alternateMirrorBase)) {
    try {
        Invoke-WebRequest -Uri "$baseUrl/$checksumName" -OutFile $checksumPath -TimeoutSec 60
        Invoke-WebRequest -Uri "$baseUrl/$archiveName" -OutFile $archivePath -TimeoutSec 1800
        $downloaded = $true
        break
    } catch {
        Write-Warning "Download thất bại từ $baseUrl: $($_.Exception.Message)"
    }
}
if (-not $downloaded) {
    throw "Không tải được Blender 4.5.14 từ nguồn chính thức hoặc mirror."
}

$checksumLine = Get-Content -LiteralPath $checksumPath | Where-Object { $_ -match [regex]::Escape($archiveName) } | Select-Object -First 1
if (-not $checksumLine) { throw "Không tìm thấy SHA-256 cho archive Blender." }
$expectedHash = ($checksumLine -split "\s+")[0].ToLowerInvariant()
$actualHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actualHash -ne $expectedHash) {
    throw "SHA-256 Blender không khớp; dừng cài đặt để tránh dùng archive hỏng hoặc bị thay đổi."
}

Expand-Archive -LiteralPath $archivePath -DestinationPath $stagePath
$blenderExe = Get-ChildItem -LiteralPath $stagePath -Filter "blender.exe" -File -Recurse | Select-Object -First 1
if (-not $blenderExe) { throw "Archive giải nén nhưng không có blender.exe." }
$sourceRoot = $blenderExe.Directory.FullName
if (Test-Path -LiteralPath $target) { throw "Đích đã tồn tại nhưng chưa có blender.exe: $target" }
Move-Item -LiteralPath $sourceRoot -Destination $target

if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw "Không tìm thấy Blender tại vị trí portable dự kiến: $executable"
}

Write-Host "Đã cài Blender 4.5.14 Cycles vào: $executable"
Write-Host "Hãy đóng gói hoặc chuyển nguyên thư mục Upgrade4K_Portable để giữ render runtime."
