# Build the Zabra PRODUCT package (plan Phase 3):
#   onedir package + portable zip + Inno Setup installer + SHA256 checksums.
# Run with:
#   powershell -ExecutionPolicy Bypass -File build-product.ps1
# Safety: refuses to run while Zabra is open; YES confirmation;
# only touches dist_product/ build_product/ (its own artifacts).

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location -LiteralPath $root
$version = "0.4.0"

# 1. Interpreter: "py -3" launcher, else "python" on PATH.
if (Get-Command py -ErrorAction SilentlyContinue) {
    $py = "py"; $pyArgs = @("-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $py = "python"; $pyArgs = @()
} else {
    throw "Python 3 was not found."
}

# 2. Never build while the app is running.
$running = Get-Process -Name "Zabra" -ErrorAction SilentlyContinue
if ($running) {
    throw "Zabra is still running. Close it (including the taskbar icon) and re-run."
}

Write-Host "Zabra PRODUCT build $version"
$answer = Read-Host "Type YES to build the product package (onedir + zip + installer)"
if ($answer -ne "YES") { Write-Host "Build aborted; nothing was changed."; exit 1 }

# 3. Dependencies.
foreach ($pkg in @("pyinstaller", "PySide6")) {
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & $py @pyArgs -m pip show $pkg 2>$null | Out-Null
    $ok = ($LASTEXITCODE -eq 0); $ErrorActionPreference = $old
    if (-not $ok) {
        & $py @pyArgs -m pip install $pkg
        if ($LASTEXITCODE -ne 0) { throw "pip install $pkg failed." }
    }
}

# 4. Stage the renamed encoder for the product spec (reference copy untouched).
& (Join-Path $root "build_encoder.ps1") -Destination (Join-Path $root "build-tools\encoder\ZabraEncoder.exe")
if ($LASTEXITCODE -ne 0) { throw "Encoder staging failed." }

# 4a. Onedir build (spec bundles backend + licenses + factory preset).
& $py @pyArgs -m PyInstaller -y --distpath dist_product --workpath build_product Zabra.product.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
$pkgDir = Join-Path $root "dist_product\Zabra"
if (-not (Test-Path -LiteralPath (Join-Path $pkgDir "Zabra.exe"))) {
    throw "Package exe missing: $pkgDir\Zabra.exe"
}
if (-not (Test-Path -LiteralPath (Join-Path $pkgDir "_internal\backend\ZabraEncoder.exe"))) {
    throw "Bundled backend missing: _internal\backend\ZabraEncoder.exe"
}
if (Test-Path -LiteralPath (Join-Path $pkgDir "_internal\backend\HandBrakeCLI.exe")) {
    throw "Old HandBrakeCLI.exe must not be bundled a second time"
}

# 4b. Bundle check: every runtime dependency must be inside the package.
$internal = Join-Path $pkgDir "_internal"
$required = @(
    "python3*.dll",
    "VCRUNTIME140.dll",
    "VCRUNTIME140_1.dll",
    "PySide6\MSVCP140.dll",
    "PySide6\MSVCP140_1.dll",
    "PySide6\MSVCP140_2.dll",
    "PySide6\Qt6Core.dll",
    "PySide6\Qt6Gui.dll",
    "PySide6\Qt6Widgets.dll",
    "PySide6\plugins\platforms\qwindows.dll",
    "PySide6\plugins\styles\qmodernwindowsstyle.dll",
    "backend\ZabraEncoder.exe",
    "presets\zabra-standard.json"
)
foreach ($rel in $required) {
    $target = Join-Path $internal $rel
    if (-not (Get-Item -Path $target -ErrorAction SilentlyContinue)) {
        throw "Bundle check failed: missing $rel in $internal"
    }
}
$forbidden = @(
    "Qt6VirtualKeyboard.dll",
    "qtvirtualkeyboardplugin.dll",
    "Qt6Quick.dll",
    "Qt6Qml*.dll",
    "Qt6Pdf.dll",
    "qpdf.dll"
)
foreach ($pattern in $forbidden) {
    foreach ($hit in (Get-ChildItem -LiteralPath $internal -Recurse -File -Filter $pattern -ErrorAction SilentlyContinue)) {
        throw "Bundle check failed: unused/GPL-only Qt module $($hit.Name) is bundled"
    }
}
$licDir = Join-Path $internal "licenses"
if (-not (Test-Path -LiteralPath $licDir) -or
    -not (Get-ChildItem -LiteralPath $licDir -Force -File -ErrorAction SilentlyContinue)) {
    throw "Bundle check failed: licenses\ is missing or empty"
}
Write-Host "Bundle check: PASS"

# 5. Portable zip via Python zipfile (forward-slash entries; PS 5.1
#    Compress-Archive writes backslashes that break macOS/Linux extraction).
#    --flag adds portable.flag so state stays next to the exe.
$zip = Join-Path $root "dist_product\Zabra-$version-portable.zip"
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
& $py @pyArgs "make_portable_zip.py" --source $pkgDir --dest $zip --flag
if ($LASTEXITCODE -ne 0) { throw "Portable zip build failed." }
Write-Host "Portable zip: $zip"

# 5b. Extract the portable zip and run --selftest hidden with a restricted
#     PATH and temp APPDATA/LOCALAPPDATA. Fail the build on any error.
$probe = Join-Path ([System.IO.Path]::GetTempPath()) ("zabra-portable-probe-" + [guid]::NewGuid().ToString("N"))
$probeCfgDir = Join-Path $probe "config"
New-Item -ItemType Directory -Force -Path $probeCfgDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $probe "appdata") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $probe "localappdata") | Out-Null
$probeCfg = Join-Path $probeCfgDir "config.json"
"{ }" | Set-Content -LiteralPath $probeCfg -Encoding ascii
$oldPath = $env:PATH
$oldAppData = $env:APPDATA
$oldLocalAppData = $env:LOCALAPPDATA
$oldQt = $env:QT_QPA_PLATFORM
try {
    & $py @pyArgs -c "import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" $zip $probe
    if ($LASTEXITCODE -ne 0) { throw "Portable zip extraction failed." }
    $portableExe = Join-Path $probe "Zabra\Zabra.exe"
    if (-not (Test-Path -LiteralPath $portableExe)) {
        throw "Portable selftest failed: $portableExe not found"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $probe "Zabra\_internal\base_library.zip"))) {
        throw "Portable extraction incomplete: base_library.zip missing"
    }
    $env:PATH = "C:\Windows\System32;C:\Windows"
    $env:APPDATA = Join-Path $probe "appdata"
    $env:LOCALAPPDATA = Join-Path $probe "localappdata"
    $env:QT_QPA_PLATFORM = "offscreen"
    # Start-Process -Wait is required: PowerShell does not wait for GUI exes.
    $selftestOut = Join-Path $probe "selftest.out"
    $selftestErr = Join-Path $probe "selftest.err"
    $proc = Start-Process -FilePath $portableExe `
        -ArgumentList @("--config", ('"' + $probeCfg + '"'), "--selftest") `
        -Wait -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $selftestOut -RedirectStandardError $selftestErr
    $probeRc = $proc.ExitCode
    if ($probeRc -ne 0) {
        $detail = (Get-Content -LiteralPath $selftestErr -Raw -ErrorAction SilentlyContinue)
        throw "Portable selftest failed with exit code $probeRc`n$detail"
    }
    $resultText = Get-Content -LiteralPath $selftestOut -Raw -ErrorAction SilentlyContinue
    if ($resultText -notmatch "failures:\s*0") {
        throw "Portable selftest did not report 0 failures: $resultText"
    }
    Write-Host "Portable selftest: PASS"
} finally {
    $env:PATH = $oldPath
    $env:APPDATA = $oldAppData
    $env:LOCALAPPDATA = $oldLocalAppData
    $env:QT_QPA_PLATFORM = $oldQt
    Remove-Item -LiteralPath $probe -Recurse -Force -ErrorAction SilentlyContinue
}

# 6. Inno Setup installer (per-user, no admin).
$iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
if (-not (Test-Path -LiteralPath $iscc)) {
    $iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
}
if (-not (Test-Path -LiteralPath $iscc)) {
    throw "Inno Setup 6 (ISCC.exe) not found. Install it first."
}
& $iscc "/DMyAppVersion=$version" "installer\Zabra.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compile failed." }

# 7. Checksums for the release artifacts.
$sums = Join-Path $root "dist_product\SHA256SUMS.txt"
Get-ChildItem -LiteralPath (Join-Path $root "dist_product") -File |
    Where-Object { $_.Name -like "Zabra-*$version*" } |
    ForEach-Object {
        $h = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLower()
        "$h  $($_.Name)"
    } | Set-Content -LiteralPath $sums -Encoding utf8

Write-Host "DONE:"
Write-Host "  package:   $pkgDir"
Write-Host "  portable:  $zip"
Write-Host "  installer: $(Join-Path $root "dist_product\Zabra-Setup-$version.exe")"
Write-Host "  checksums: $sums"
