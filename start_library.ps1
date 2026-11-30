# start_library.ps1 - starts the library program (python nanolib.py) and opens it in the browser.
# The desktop icon made by make_shortcut.ps1 runs this.  Closing this window stops the program.
# (Double-clicking a .ps1 file just opens it in Notepad - use the desktop icon instead.)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$Host.UI.RawUI.WindowTitle = 'Library - close this window to stop the program'

# Find a real Python 3.  A Windows "python.exe" that only opens the Microsoft Store is skipped.
function Find-Python {
    foreach ($candidate in @(@('py', '-3'), @('python'), @('python3'))) {
        if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
        $args1 = @($candidate | Select-Object -Skip 1) + '--version'
        try { $out = (& $candidate[0] @args1 2>&1 | Out-String) } catch { continue }
        if ($out -match '^\s*Python 3\.') { return , $candidate }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host ''
    Write-Host 'Python 3 was not found on this computer.' -ForegroundColor Red
    Write-Host 'Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),'
    Write-Host 'then double-click the Library icon again.'
    Write-Host ''
    Read-Host 'Press Enter to close this window'
    exit 1
}

Write-Host 'Starting the library...  (leave this window open while the library is in use)'
$extra = @($py | Select-Object -Skip 1)
& $py[0] @extra 'nanolib.py'
$code = $LASTEXITCODE

if ($code -ne 0) {
    Write-Host ''
    Write-Host "The library program stopped with an error (code $code)." -ForegroundColor Red
    Read-Host 'Press Enter to close this window'
}
exit $code
