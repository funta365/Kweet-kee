param(
    [string]$Python = 'python',
    [string]$Compiler = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath $Compiler -PathType Leaf)) {
        throw 'Inno Setup 6 is required. Supply -Compiler if installed in a different folder.'
    }
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $PSScriptRoot 'build\pyinstaller-cache'
    & $Python -m PyInstaller --noconfirm --onedir --windowed --name Kweet-kee-Demo --exclude-module numpy `
        --add-data 'DejaVuSans.ttf:.' --add-data 'DejaVuSans-Bold.ttf:.' main.py
    if ($LASTEXITCODE) { throw "PyInstaller failed ($LASTEXITCODE)." }
    # QtCore imports the unversioned Windows ICU API. A separately collected
    # ICU DLL exports versioned symbols and shadows the intended Windows DLL.
    $runtimeDir = Join-Path $PSScriptRoot 'dist\Kweet-kee-Demo\_internal'
    foreach ($dll in @('icuuc.dll', 'icudt78.dll')) {
        $path = Join-Path $runtimeDir $dll
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            Remove-Item -LiteralPath $path
        }
    }
    & $Compiler 'installer.iss'
    if ($LASTEXITCODE) { throw "Inno Setup failed ($LASTEXITCODE)." }
} finally {
    Pop-Location
}
