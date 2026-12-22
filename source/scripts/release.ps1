# EStart release: build exe -> portable zip -> Inno setup
# Usage: powershell -ExecutionPolicy Bypass -File source\scripts\release.ps1
$ErrorActionPreference = "Continue"

$source = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$root   = [IO.Path]::GetFullPath((Join-Path $source ".."))
$dist   = Join-Path $root "release"
$iss    = Join-Path $source "installer\EStart.iss"
$seedDb = Join-Path $source "data\estart.db"
$docs   = Join-Path $source "docs\$([char]0x4F7F)$([char]0x7528)$([char]0x8BF4)$([char]0x660E).md"

if (-not (Test-Path (Join-Path $source "src\app.py"))) { Write-Host "SOURCE RESOLVE FAILED"; exit 1 }

# 1. Read version from app.py: APP_VERSION = "v0.3.1"
$appPy = Join-Path $source "src\app.py"
$line  = Select-String -Path $appPy -Pattern 'APP_VERSION\s*=\s*"v?([\d.]+)"' | Select-Object -First 1
if (-not $line) { Write-Host "VERSION NOT FOUND"; exit 1 }
$Version = $line.Matches[0].Groups[1].Value
Write-Host "==> EStart version $Version"

# 2. Build exe (reuse build.ps1)
& (Join-Path $PSScriptRoot "build.ps1")
if ($LASTEXITCODE -ne 0) { Write-Host "BUILD FAILED"; exit 1 }

$exe = Join-Path $dist "EStart.exe"
if (-not (Test-Path $exe)) { Write-Host "EXE MISSING: $exe"; exit 1 }

# 3. Portable zip: stage EStart/ with exe + seed db + readme
$stage = Join-Path $env:TEMP "estart_portable"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
$stageApp = Join-Path $stage "EStart"
New-Item -ItemType Directory -Force -Path (Join-Path $stageApp "data") | Out-Null
Copy-Item $exe (Join-Path $stageApp "EStart.exe") -Force
Copy-Item $seedDb (Join-Path $stageApp "data\estart.db") -Force
if (Test-Path $docs) { Copy-Item $docs (Join-Path $stageApp (Split-Path $docs -Leaf)) -Force }

$zip = Join-Path $dist "EStart-$Version-portable.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($stageApp, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $true)
Remove-Item $stage -Recurse -Force
Write-Host "==> Portable zip: $zip"

# 4. Inno Setup package
$iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { $iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $iscc)) { $iscc = "C:\Program Files\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $iscc)) {
    Write-Host "WARN: ISCC.exe not found, setup package skipped."
} else {
    & $iscc "/DMyAppVersion=$Version" $iss
    if ($LASTEXITCODE -ne 0) { Write-Host "INNO FAILED"; exit 1 }
}

# 5. Release manifest
Write-Host "`n==> Release artifacts:"
Get-ChildItem $dist -File | Where-Object { $_.Name -ne "EStart.exe" } |
    Select-Object Name, @{n="SizeKB";e={[math]::Round($_.Length/1KB,1)}}, LastWriteTime |
    Format-Table -AutoSize
