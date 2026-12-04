# Stage the bundled encoder as ZabraEncoder.exe and edit ONLY its Windows
# version-resource strings. The reference HandBrakeCLI.exe is never modified.
param([Parameter(Mandatory = $true)][string]$Destination)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$toolDir = Join-Path $root "build-tools"
$rcedit = Join-Path $toolDir "rcedit-x64.exe"
$version = "v2.0.0"
$expectedHash = "3e7801db1a5edbec91b49a24a094aad776cb4515488ea5a4ca2289c400eade2a"
$url = "https://github.com/electron/rcedit/releases/download/$version/rcedit-x64.exe"

# Download the pinned build-only tool once and verify it every time.
if (-not (Test-Path -LiteralPath $rcedit)) {
    New-Item -ItemType Directory -Force -Path $toolDir | Out-Null
    Invoke-WebRequest -Uri $url -OutFile $rcedit -UseBasicParsing
}
$actualHash = (Get-FileHash -LiteralPath $rcedit -Algorithm SHA256).Hash.ToLower()
if ($actualHash -ne $expectedHash) {
    throw "rcedit $version SHA-256 mismatch: $actualHash (expected $expectedHash)"
}

$source = Join-Path $root "tools\HandBrakeCLI\HandBrakeCLI.exe"
if (-not (Test-Path -LiteralPath $source)) {
    throw "Reference encoder missing: $source"
}
$destDir = [System.IO.Path]::GetDirectoryName($Destination)
New-Item -ItemType Directory -Force -Path $destDir | Out-Null
Copy-Item -LiteralPath $source -Destination $Destination -Force

# Version strings only. No code, data, icon or signature is preserved/faked.
& $rcedit $Destination `
    --set-version-string FileDescription "Zabra Encoder" `
    --set-version-string ProductName "Zabra Encoder" `
    --set-version-string InternalName "ZabraEncoder" `
    --set-version-string OriginalFilename "ZabraEncoder.exe" `
    --set-version-string CompanyName "Zabra (based on HandBrake)" `
    --set-file-version "1.11.2" `
    --set-product-version "1.11.2"
if ($LASTEXITCODE -ne 0) { throw "rcedit failed on $Destination" }

$desc = (Get-Item -LiteralPath $Destination).VersionInfo.FileDescription
if ($desc -ne "Zabra Encoder") {
    throw "Version resource check failed: FileDescription='$desc'"
}
$tmpOut = Join-Path $toolDir "version.out"
$tmpErr = Join-Path $toolDir "version.err"
try {
    $proc = Start-Process -FilePath $Destination -ArgumentList "--version" `
        -Wait -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $tmpOut -RedirectStandardError $tmpErr
    $versionOut = Get-Content -LiteralPath $tmpOut -Raw -ErrorAction SilentlyContinue
} finally {
    Remove-Item -LiteralPath $tmpOut, $tmpErr -Force -ErrorAction SilentlyContinue
}
if ($proc.ExitCode -ne 0 -or $versionOut -notmatch "HandBrake 1\.11\.2") {
    throw "Encoder --version check failed: $versionOut"
}

Write-Host "Encoder staged: $Destination"
Write-Host "  rcedit: $version (SHA-256 $expectedHash)"
Write-Host "  FileDescription: $desc; version: HandBrake 1.11.2"
