# Install only the Coach interface next to the existing SHARINGAN services.
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'PokerSharingan'
$target = Join-Path $root 'coach-studio'
$runtime = Join-Path $root 'studio-runtime'
$pythonRoot = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312'
$python = Join-Path $pythonRoot 'python.exe'
$pythonw = Join-Path $pythonRoot 'pythonw.exe'
if (-not (Test-Path -LiteralPath "$root\phone-coach\live.py")) { throw 'Local Sharingan backend missing' }
if (-not (Test-Path -LiteralPath "$runtime\PySide6\QtWidgets.pyd")) {
    & $python -m pip install --disable-pip-version-check --target $runtime --only-binary=:all: 'PySide6-Essentials==6.10.3'
    if ($LASTEXITCODE) { throw 'Could not install the local Qt runtime' }
}
[void](New-Item -Path $target -ItemType Directory -Force)
$files = 'studio.py','mirror.py','archive.py','practice.py','engine.py','panels.py','ui.py','README.md',
         'verified_live.py','rebet_faces.py','rebet-glyphs.npz','pinned_rebet.py','precompute.py',
         'live_stats.py','calculations.cjs','rebet_betting.py'
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination (Join-Path $target $file)
}
Push-Location -LiteralPath $target
try {
    & $python -B -c "from studio import *; a=QApplication([]); img=logo(128).toImage(); assert img.save('Sharingan.ico','ICO');print('Sharingan Coach modules and icon ready')"
    if ($LASTEXITCODE) { throw 'Interface test failed' }
} finally {
    Pop-Location
}
$desk = [Environment]::GetFolderPath('DesktopDirectory')
$link = Join-Path $desk 'Sharingan Coach.lnk'
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
if ($shortcut.TargetPath -and $shortcut.WorkingDirectory -ne $target) { throw "An unrelated shortcut already exists at $link" }
$shortcut.TargetPath = $pythonw
$shortcut.WorkingDirectory = $target
$shortcut.Arguments = '-B "' + (Join-Path $target 'studio.py') + '"'
$shortcut.IconLocation = (Join-Path $target 'Sharingan.ico') + ',0'
$shortcut.Description = 'Local poker coach with iPhone mirroring, hand review and practice'
$shortcut.Save()
Write-Output $link
