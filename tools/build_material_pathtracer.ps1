$ErrorActionPreference = "Stop"

$toolsRoot = $PSScriptRoot
$packageRoot = Join-Path $toolsRoot "material_pathtracer_build"
$entry = Join-Path $toolsRoot "material_pathtracer_entry.js"
$stagedEntry = Join-Path $packageRoot "material_pathtracer_entry.js"
$output = Join-Path (Split-Path -Parent $toolsRoot) "app\static\libs\material-pathtracer-runtime.js"
$esbuild = Join-Path $packageRoot "node_modules\.bin\esbuild.cmd"

if (-not (Test-Path -LiteralPath (Join-Path $packageRoot "package-lock.json"))) {
    throw "Missing pinned package-lock.json beside package.json."
}
if (-not (Test-Path -LiteralPath (Join-Path $packageRoot "node_modules"))) {
    & npm ci --prefix $packageRoot --ignore-scripts
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed ($LASTEXITCODE)." }
}

New-Item -ItemType Directory -Path (Split-Path -Parent $output) -Force | Out-Null
Copy-Item -LiteralPath $entry -Destination $stagedEntry -Force
Push-Location $packageRoot
try {
    & $esbuild $stagedEntry --bundle --format=iife --global-name=MaterialPathTracerRuntime --minify --legal-comments=none --outfile=$output
    if ($LASTEXITCODE -ne 0) { throw "esbuild failed ($LASTEXITCODE)." }
} finally {
    Pop-Location
    Remove-Item -LiteralPath $stagedEntry -Force -ErrorAction SilentlyContinue
}

$licensePaths = @(
    (Join-Path $packageRoot "node_modules\three\LICENSE"),
    (Join-Path $packageRoot "node_modules\three-gpu-pathtracer\LICENSE"),
    (Join-Path $packageRoot "node_modules\three-mesh-bvh\LICENSE"),
    (Join-Path $packageRoot "node_modules\esbuild\LICENSE.md")
)
$licenseText = foreach ($licensePath in $licensePaths) {
    if (Test-Path -LiteralPath $licensePath) {
        "===== $([IO.Path]::GetFileName((Split-Path -Parent $licensePath))) ====="
        Get-Content -LiteralPath $licensePath -Raw
    }
}
Set-Content -LiteralPath (Join-Path (Split-Path -Parent $output) "material-pathtracer-LICENSES.txt") -Value ($licenseText -join "`r`n") -Encoding UTF8
Write-Host "Bundled GPU path tracer: $output"
