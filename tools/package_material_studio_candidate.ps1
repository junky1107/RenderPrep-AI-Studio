param(
    [string]$PortableRoot = (Join-Path $PSScriptRoot '..\Upgrade4K_Portable'),
    [string]$OutputPath = (Join-Path $PSScriptRoot '..\Upgrade4K_Portable_v1.2_candidate.zip')
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression

$portable = (Resolve-Path -LiteralPath $PortableRoot).Path
$outputFullPath = [System.IO.Path]::GetFullPath($OutputPath)
$portablePrefix = $portable.TrimEnd('\') + '\'
if ($outputFullPath.StartsWith($portablePrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'The candidate ZIP must be written outside the portable runtime folder.'
}
if (Test-Path -LiteralPath $outputFullPath) {
    throw "Refusing to overwrite an existing candidate archive: $outputFullPath"
}

$parent = Split-Path -Parent $outputFullPath
if (-not (Test-Path -LiteralPath $parent)) {
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
}

# Deliberately omit personal databases, source maps (including sample), render output, and temporary files.
# The public-tunnel launcher is omitted because the local app has no user authentication.
$topLevelFiles = @(
    'Chay_AI_4K_Studio.bat',
    'Chay_An_Cua_So.vbs',
    'Mo_Thu_Muc_Anh.bat',
    'Stop_AI_4K_Studio.bat',
    'README_HUONG_DAN.txt'
)
$topLevelDirectories = @('app', 'models', 'python_embeded', 'render_runtime', 'tools')
$files = [System.Collections.Generic.List[System.IO.FileInfo]]::new()

foreach ($relativeFile in $topLevelFiles) {
    $fullPath = Join-Path $portable $relativeFile
    if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) {
        throw "Required portable file is missing: $relativeFile"
    }
    $files.Add((Get-Item -LiteralPath $fullPath))
}

foreach ($relativeDirectory in $topLevelDirectories) {
    $fullPath = Join-Path $portable $relativeDirectory
    if (-not (Test-Path -LiteralPath $fullPath -PathType Container)) {
        throw "Required portable directory is missing: $relativeDirectory"
    }
    $directoryItems = Get-ChildItem -LiteralPath $fullPath -Directory -Recurse -Force
    foreach ($directory in $directoryItems) {
        if (($directory.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Refusing to package a reparse-point directory: $($directory.FullName)"
        }
    }
    $items = Get-ChildItem -LiteralPath $fullPath -File -Recurse -Force
    foreach ($item in $items) {
        if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Refusing to package a reparse-point file: $($item.FullName)"
        }
        if ($item.Extension -in @('.pyc', '.pyo', '.log', '.tmp')) { continue }
        $relativeParts = $item.FullName.Substring($portablePrefix.Length).Replace([char]92, [char]47).Split([char]47)
        if (@($relativeParts | Where-Object { $_ -in @('.git', '__pycache__', '.pytest_cache') }).Count -gt 0) { continue }
        $files.Add($item)
    }
}

$stream = [System.IO.File]::Open($outputFullPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
try {
    $archive = [System.IO.Compression.ZipArchive]::new($stream, [System.IO.Compression.ZipArchiveMode]::Create, $false)
    try {
        foreach ($file in $files) {
            if (-not $file.FullName.StartsWith($portablePrefix, [System.StringComparison]::OrdinalIgnoreCase)) { throw "File escaped the portable root: $($file.FullName)" }
            $relative = $file.FullName.Substring($portablePrefix.Length).Replace([string][char]92, [string][char]47)
            if ($relative -match '^(data|inputs|outputs|temp)/') {
                throw "Personal runtime data entered the release allowlist: $relative"
            }
            $compression = if ($file.Extension -match '^\.(py|txt|html|js|css|json|xml|md|bat|vbs|toml|cfg|ini|ps1|ms)$') {
                [System.IO.Compression.CompressionLevel]::Optimal
            } else {
                [System.IO.Compression.CompressionLevel]::NoCompression
            }
            $entry = $archive.CreateEntry($relative, $compression)
            $entry.LastWriteTime = [DateTimeOffset]::new($file.LastWriteTime)
            $inputStream = [System.IO.File]::OpenRead($file.FullName)
            try {
                $entryStream = $entry.Open()
                try { $inputStream.CopyTo($entryStream) }
                finally { $entryStream.Dispose() }
            }
            finally { $inputStream.Dispose() }
        }
    }
    finally { $archive.Dispose() }
}
catch {
    if (Test-Path -LiteralPath $outputFullPath) { Remove-Item -LiteralPath $outputFullPath -Force }
    throw
}
finally { $stream.Dispose() }

$archiveInfo = Get-Item -LiteralPath $outputFullPath
[PSCustomObject]@{
    Path = $archiveInfo.FullName
    IncludedFiles = $files.Count
    SizeBytes = $archiveInfo.Length
    ExcludedTopLevel = @('data', 'inputs', 'outputs', 'sample', 'temp', 'Publish_Online_ngrok.bat')
}
