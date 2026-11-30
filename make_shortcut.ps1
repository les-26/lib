# make_shortcut.ps1 - puts a "Library" icon on this computer's desktop that runs start_library.ps1.
# Run it once on the library PC, after copying this folder there (a shortcut remembers the folder
# it points to, so run it again if the folder is moved):
#
#     powershell -ExecutionPolicy Bypass -File .\make_shortcut.ps1
#
# The icon picture is made from bookhouse.jpg (cropped to a square) and kept as data\library.ico.

param([string]$Name = 'Library')

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$launcher = Join-Path $PSScriptRoot 'start_library.ps1'
$source   = Join-Path $PSScriptRoot 'bookhouse.jpg'
$icon     = Join-Path $PSScriptRoot 'data\library.ico'
if (-not (Test-Path -LiteralPath $launcher)) { throw "Cannot find $launcher" }

# --- build library.ico (PNG images inside an .ico, sizes 256/48/32/16) if it is not there yet ---
function New-LibraryIcon($jpg, $ico) {
    $img = [System.Drawing.Image]::FromFile($jpg)
    try {
        $side = [Math]::Min($img.Width, $img.Height)           # centre square
        $crop = New-Object System.Drawing.Rectangle ([int](($img.Width - $side) / 2)), 0, $side, $side
        $png = @()
        foreach ($size in 256, 48, 32, 16) {
            $bmp = New-Object System.Drawing.Bitmap $size, $size
            $g = [System.Drawing.Graphics]::FromImage($bmp)
            $g.InterpolationMode = 'HighQualityBicubic'
            $g.DrawImage($img, (New-Object System.Drawing.Rectangle 0, 0, $size, $size), $crop, 'Pixel')
            $g.Dispose()
            $ms = New-Object System.IO.MemoryStream
            $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
            $bmp.Dispose()
            $png += , @($size, $ms.ToArray())
        }
    } finally { $img.Dispose() }
    $out = New-Object System.IO.MemoryStream
    $w = New-Object System.IO.BinaryWriter $out
    $w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]$png.Count)     # ICONDIR
    $offset = 6 + 16 * $png.Count
    foreach ($p in $png) {
        $dim = if ($p[0] -ge 256) { 0 } else { $p[0] }                           # 0 means 256
        $w.Write([byte]$dim); $w.Write([byte]$dim); $w.Write([byte]0); $w.Write([byte]0)
        $w.Write([uint16]1); $w.Write([uint16]32)
        $w.Write([uint32]$p[1].Length); $w.Write([uint32]$offset)
        $offset += $p[1].Length
    }
    foreach ($p in $png) { $w.Write($p[1]) }
    $w.Flush()
    [System.IO.File]::WriteAllBytes($ico, $out.ToArray())
}

$useIcon = $false
if (-not (Test-Path -LiteralPath $icon) -and (Test-Path -LiteralPath $source)) {
    New-LibraryIcon $source $icon
}
if (Test-Path -LiteralPath $icon) { $useIcon = $true }

# --- the shortcut ---
$desktop = [Environment]::GetFolderPath('Desktop')            # follows OneDrive-redirected desktops
$link = Join-Path $desktop "$Name.lnk"
$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($link)
$sc.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$sc.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$launcher`""
$sc.WorkingDirectory = $PSScriptRoot
$sc.Description = 'Start the library program'
$sc.WindowStyle = 1
if ($useIcon) { $sc.IconLocation = "$icon,0" }
$sc.Save()
Write-Host "Created: $link"
