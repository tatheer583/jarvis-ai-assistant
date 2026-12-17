# One-time local setup: create the Jarvis Python runtime and install dependencies.
# The desktop app, Launch-Jarvis.cmd and scripts/build_desktop.ps1 all use the
# runtime this script creates at %LOCALAPPDATA%\Jarvis\runtime.
#
# Usage:
#   powershell -File scripts\setup_local.ps1            # engine + desktop dependencies
#   powershell -File scripts\setup_local.ps1 -Voice     # also install the optional personal-voice engine
param([switch]$Voice)
$ErrorActionPreference = "Stop"
$Project = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Runtime = Join-Path $env:LOCALAPPDATA "Jarvis\runtime"

$PythonExe = Join-Path $Runtime "Scripts\python.exe"

function Test-Python311([string]$Path) {
    if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    try {
        & $Path -c "import sys; sys.exit(sys.version_info[:2] != (3, 11))" 2>$null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
}

function Find-Python311 {
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
    $python = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue
    foreach ($path in @(
            $launcher.Source,
            (Join-Path $env:LOCALAPPDATA "Programs\Python\Launcher\py.exe"),
            $python.Source,
            (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
            "C:\Program Files\Python311\python.exe",
            "C:\Program Files (x86)\Python311\python.exe")) {
        if (-not $path -or -not (Test-Path -LiteralPath $path)) { continue }
        if ($path -like "*\py.exe") {
            try { $path = & $path -3.11 -c "import sys; print(sys.executable)" 2>$null }
            catch { continue }
        }
        if (Test-Python311 $path) { return $path }
    }
    # uv manages standalone interpreters that may not be registered on PATH.
    if (Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue) {
        try {
            $path = uv.exe python find --offline --system 3.11 2>$null
            if (Test-Python311 $path) { return $path }
        } catch { Write-Verbose "No local Python 3.11 found by uv." }
    }
    throw "Install Python 3.11 from https://www.python.org/downloads/ and run setup again."
}

if (Test-Python311 $PythonExe) {
    Write-Host "Using the existing runtime at $Runtime" -ForegroundColor Green
} else {
    $BasePython = Find-Python311
    $Config = Join-Path $Runtime "pyvenv.cfg"
    if (Test-Path -LiteralPath $Config) {
        if (-not (Select-String -LiteralPath $Config -Pattern '^version\s*=\s*3\.11\.' -Quiet)) {
            throw "The runtime at $Runtime is not a Python 3.11 environment. Move it aside and rerun setup."
        }
        # Refresh only the interpreter and venv metadata. Keep installed packages.
        Copy-Item -LiteralPath $Config -Destination "$Config.$(Get-Date -Format yyyyMMddHHmmss).bak"
        Write-Host "Repairing the Jarvis runtime with $BasePython..."
        & $BasePython -m venv --upgrade $Runtime
    } else {
        Write-Host "Creating the Jarvis runtime at $Runtime..."
        & $BasePython -m venv $Runtime
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Python311 $PythonExe)) {
        throw "Could not prepare the Python runtime. Close Jarvis and run setup again."
    }
}

& $PythonExe -m pip install --disable-pip-version-check -r (Join-Path $Project "Requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Installing Jarvis dependencies failed. Check your internet connection and try again." }

# PyQt5 bundles a 2020-era Visual C++ runtime next to its Qt binaries. When the
# GUI loads Qt before the speech stack, that old MSVCP140.dll wins process-wide
# and crashes ctranslate2/onnxruntime with 0xc0000005. Replace the bundled
# copies with the system runtime when the system one is newer.
$qtBin = Join-Path $Runtime "Lib\site-packages\PyQt5\Qt5\bin"
if (Test-Path -LiteralPath $qtBin) {
    foreach ($name in @("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
                        "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll")) {
        $systemCopy = Join-Path $env:SystemRoot "System32\$name"
        $qtCopy = Join-Path $qtBin $name
        if ((Test-Path -LiteralPath $systemCopy) -and (Test-Path -LiteralPath $qtCopy)) {
            Copy-Item -LiteralPath $systemCopy -Destination $qtCopy -Force
        }
    }
}

if ($Voice) {
    & $PythonExe -m pip install -r (Join-Path $Project "Requirements.voice.txt")
    if ($LASTEXITCODE -ne 0) { throw "Installing the optional personal-voice engine failed." }
}

Write-Host ""
Write-Host "The Jarvis runtime is ready: $Runtime" -ForegroundColor Green
Write-Host "Next steps:"
Write-Host "  1. Download the local speech and chat models (about 1.3 GB, one time):"
Write-Host "       & `"$PythonExe`" -X utf8 `"$Project\scripts\download_models.py`""
Write-Host "     Or start Jarvis and use Settings > Download speech & chat models."
Write-Host "  2. Launch the desktop assistant:"
Write-Host "       $Project\Launch-Jarvis.cmd"
Write-Host "     Or from source:  & `"$PythonExe`" `"$Project\Main.py`""
