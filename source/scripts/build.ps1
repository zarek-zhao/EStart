# EStart 打包脚本：源码(source\) -> 产物(release\EStart.exe)（onefile / windowed）
# 用法： powershell -ExecutionPolicy Bypass -File source\scripts\build.ps1
$ErrorActionPreference = "Continue"

$source = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$root   = [IO.Path]::GetFullPath((Join-Path $source ".."))
if (-not (Test-Path (Join-Path $source "src\app.py"))) {
    Write-Host "SOURCE RESOLVE FAILED: $source"
    exit 1
}
$src  = Join-Path $source "src"
$app  = Join-Path $src "app.py"
$dist = Join-Path $root "release"
$work = Join-Path $source "build"
$ver  = Join-Path $source "assets\version_info.txt"

# 1. 强杀残留进程（onefile 父子两进程，避免 WinError 5）
Get-Process EStart -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 600

# 2. 语法编译检查
$modules = "app.py", "database.py", "icons.py", "launcher.py", "theme.py"
foreach ($m in $modules) {
    python -m py_compile (Join-Path $src $m)
    if ($LASTEXITCODE -ne 0) { Write-Host "py_compile FAILED: $m"; exit 1 }
}

# 3. 先删旧 exe，避免失败时旧包被当成新包
$exe = Join-Path $dist "EStart.exe"
if (Test-Path $exe) { Remove-Item $exe -Force }

# 4. PyInstaller（所有路径用绝对路径；日志落盘，用 exit code 判成败）
$log = Join-Path $env:TEMP "estart_pyinstaller.log"
python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name "EStart" `
    --version-file "$ver" `
    --hidden-import win32com.client `
    --hidden-import PySide6.QtSvg `
    --distpath "$dist" --workpath "$work" --specpath "$work" `
    "$app" *> $log

if ($LASTEXITCODE -ne 0) {
    Write-Host "PyInstaller FAILED, tail log:"
    Get-Content $log -Tail 20
    exit 1
}

Write-Host "BUILD OK: $exe"
