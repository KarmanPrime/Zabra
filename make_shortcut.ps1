# Create / refresh the Zabra desktop shortcut.
# Uses the built exe when present; otherwise launches the Python script with
# pythonw.exe (no console window).  Run with:
#   powershell -ExecutionPolicy Bypass -File make_shortcut.ps1

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$link = Join-Path $desktop "Zabra.lnk"
$exe = Join-Path $root "Zabra.exe"
$icon = Join-Path $root "icon.ico"

$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($link)
$s.WorkingDirectory = $root
$s.Description = "Zabra - finished downloads to encoded movies"

if (Test-Path -LiteralPath $exe) {
    $s.TargetPath = $exe
    $s.Arguments = ""
    if (Test-Path -LiteralPath $icon) { $s.IconLocation = "$icon,0" }
    else { $s.IconLocation = "$exe,0" }
} else {
    # Resolve pythonw.exe from the same interpreter that "py -3" selects.
    $pyw = (& py -3 -c "import os,sys; p=os.path.join(os.path.dirname(sys.executable),'pythonw.exe'); print(p if os.path.exists(p) else sys.executable)" 2>$null).Trim()
    if (-not $pyw) { $pyw = "pythonw.exe" }
    $s.TargetPath = $pyw
    $s.Arguments = '"{0}"' -f (Join-Path $root "zabra.py")
    if (Test-Path -LiteralPath $icon) { $s.IconLocation = "$icon,0" }
}

$s.Save()
Write-Output "SHORTCUT_CREATED: $link"
