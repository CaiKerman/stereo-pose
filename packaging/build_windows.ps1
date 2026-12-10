# Build on Windows only. Runtime is offline; no license prompt or runtime gate.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repo

# Locate a local default pose weight before touching any existing distribution.
$model = @(".\yolo11n-pose.pt", "dist\StereoPose\yolo11n-pose.pt", "build\portable_user_data\yolo11n-pose.pt") |
    Where-Object { Test-Path $_ -PathType Leaf } | Select-Object -First 1
if (-not $model) {
    throw "Local yolo11n-pose.pt is missing. Copy your existing model into the repository root and run again."
}
$model = (Resolve-Path $model).Path
$stage = "build\package_source"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Copy-Item "RUN_ME.py" (Join-Path $stage "RUN_ME.py")
Copy-Item "src\stereo_pose" (Join-Path $stage "stereo_pose") -Recurse
Copy-Item $model (Join-Path $stage "yolo11n-pose.pt")

# Move the entire previous package aside; do not delete user data.
$old = "dist\StereoPose"
$previous = Join-Path $repo ("build\portable_previous_" + [Guid]::NewGuid().ToString("N"))
$legacy = Join-Path $repo "build\portable_user_data"
$hadOld = Test-Path $old
if ($hadOld) { Move-Item $old $previous }
$success = $false
try {
    $pack_mode = "PyArmor-obfuscated"
    pyarmor gen --pack "packaging\StereoPose.spec" -r (Join-Path $stage "RUN_ME.py") (Join-Path $stage "stereo_pose")
    $pack_exit = $LASTEXITCODE
    if ($pack_exit -ne 0 -or -not (Test-Path "dist\StereoPose\StereoPose.exe" -PathType Leaf)) {
        Write-Warning "PyArmor did not produce a protected EXE. Falling back to ordinary PyInstaller bytecode packaging (NOT encrypted or obfuscated)."
        $pack_mode = "PyInstaller-bytecode"
        # Never mix partially built protected files with the fallback.
        if (Test-Path $old) { Remove-Item $old -Recurse -Force }
        python -m PyInstaller --noconfirm --clean "packaging\StereoPose.spec"
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
    }
    $exe = Join-Path $repo "dist\StereoPose\StereoPose.exe"
    if (-not (Test-Path $exe -PathType Leaf)) { throw "No new EXE was produced." }
    New-Item -ItemType Directory -Force -Path "dist\StereoPose\configs" | Out-Null
    Copy-Item "configs\default.json" "dist\StereoPose\configs\default.json" -Force
    Copy-Item (Join-Path $stage "yolo11n-pose.pt") "dist\StereoPose\yolo11n-pose.pt" -Force
    Copy-Item "packaging\README_WINDOWS.txt" "dist\StereoPose\README_WINDOWS.txt" -Force
    Copy-Item "docs\instructions\006_PROJECTION_MODEL_EXPERIMENT.md" "dist\StereoPose\PR10_projection_guide.md" -Force

    # Restore only editable user data. The complete previous package is retained.
    $data = if ($hadOld) { $previous } else { $legacy }
    foreach ($name in @("config.json", "runtime", "用户数据")) {
        $item = Join-Path $data $name
        if (Test-Path $item) { Copy-Item $item $old -Recurse -Force }
    }
    if (Test-Path $data) {
        Get-ChildItem $data -Filter "*.pt" -File | ForEach-Object {
            Copy-Item $_.FullName $old -Force
        }
    }
    # Build-time acceptance check only: no cameras, no user configuration edits.
    $smoke = Start-Process -FilePath $exe -ArgumentList "--package-smoke-test" -Wait -PassThru
    if ($smoke.ExitCode -ne 0) {
        throw "Packaged import/model/CPU inference smoke test failed. See runtime/cache/logs/package_smoke.log in the failed package."
    }
    Set-Content "dist\StereoPose\PACKAGING_MODE.txt" -Value $pack_mode -Encoding utf8
    $success = $true
    Write-Host "Windows portable package: $exe"
    Write-Host "Packaging mode: $pack_mode"
    if ($hadOld) { Write-Host "Previous package retained: $previous" }
} finally {
    if (-not $success) {
        if (Test-Path $old) {
            Move-Item $old (Join-Path $repo ("build\portable_failed_" + [Guid]::NewGuid().ToString("N")))
        }
        if ($hadOld -and (Test-Path $previous)) { Move-Item $previous $old }
        Write-Warning "Build failed; previous distribution restored if one existed."
    }
}
