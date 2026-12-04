# Build Zabra.exe with PyInstaller. The legacy MovieCanon.exe is left untouched.
# Run with:
#   powershell -ExecutionPolicy Bypass -File build.ps1
#
# Safety: this script refuses to run while Zabra is open, and asks for
# confirmation before writing the exe. Any previous Zabra.exe is backed up.

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location -LiteralPath $root

# 1. Pick an interpreter: "py -3" launcher, else "python" on PATH.
if (Get-Command py -ErrorAction SilentlyContinue) {
    $py = "py"
    $pyArgs = @("-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $py = "python"
    $pyArgs = @()
} else {
    throw "Python 3 was not found. Install Python 3.14 or make sure py/python is on PATH."
}

# 2. Never replace an exe that is in use.
$running = Get-Process -Name "Zabra" -ErrorAction SilentlyContinue
if ($running) {
    throw "Zabra is still running. Close it (including the taskbar icon) and run build.ps1 again."
}

Write-Host "Zabra build"
Write-Host "  Interpreter: $py $($pyArgs -join ' ')"
Write-Host "  Source:      $root\zabra.py"
Write-Host "  Output exe:  $root\Zabra.exe"
$answer = Read-Host "Close Zabra and type YES to build the exe"
if ($answer -ne "YES") {
    Write-Host "Build aborted; nothing was changed."
    exit 1
}

# 3. Install PyInstaller only if it is missing.
#    pip writes a harmless WARNING to stderr when a package is absent; with
#    $ErrorActionPreference = Stop that would abort the script, so relax it
#    for this probe only.
$oldPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $py @pyArgs -m pip show pyinstaller 2>$null | Out-Null
$installed = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = $oldPref
if (-not $installed) {
    Write-Host "Installing PyInstaller..."
    & $py @pyArgs -m pip install pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "Could not install PyInstaller." }
}

# The GUI now needs PySide6 at runtime.
$ErrorActionPreference = "Continue"
& $py @pyArgs -m pip show PySide6 2>$null | Out-Null
$installed = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = $oldPref
if (-not $installed) {
    Write-Host "Installing PySide6..."
    & $py @pyArgs -m pip install PySide6
    if ($LASTEXITCODE -ne 0) { throw "Could not install PySide6." }
}

# 4. Stage the renamed encoder next to the dev exe (reference copy untouched).
& (Join-Path $root "build_encoder.ps1") -Destination (Join-Path $root "tools\ZabraEncoder.exe")
if ($LASTEXITCODE -ne 0) { throw "Encoder staging failed." }

# 5. Build.  Runtime data stays next to the exe; the logo and icon are also
#    bundled so the GUI can load them from any layout.
& $py @pyArgs -m PyInstaller -y Zabra.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$built = Join-Path $root "dist\Zabra.exe"
if (-not (Test-Path -LiteralPath $built)) { throw "Build produced no exe: $built" }

# 6. Back up any previous Zabra.exe, then copy the new one into place.
#    MovieCanon.exe is deliberately left in place for a manual switch-over.
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$bk = Join-Path $root "backups"
New-Item -ItemType Directory -Force -Path $bk | Out-Null
$oldExe = Join-Path $root "Zabra.exe"
if (Test-Path -LiteralPath $oldExe) {
    $backup = Join-Path $bk "Zabra.$stamp.exe"
    Copy-Item -LiteralPath $oldExe -Destination $backup -Force
    Write-Host "Old exe backed up to $backup"
}
Copy-Item -LiteralPath $built -Destination $oldExe -Force

Write-Host "DONE: $oldExe"
Write-Host "Keep tools\ZabraEncoder.exe, config.json and icon.ico next to the exe. The factory preset is always used."
