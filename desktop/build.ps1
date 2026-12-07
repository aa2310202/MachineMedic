# SPDX-License-Identifier: MIT
# =============================================================================
#  MachineMedic Desktop - build.ps1
#  Builds desktop\dist\MachineMedic.exe (one file, no console) with PyInstaller.
#
#  The Python virtual environment and PyInstaller's work folder live OUTSIDE the
#  repository (%LOCALAPPDATA%\MachineMedic-build) so OneDrive/Dropbox never sync
#  hundreds of MB of build files.  Only the finished .exe lands in desktop\dist.
#
#  Usage (PowerShell):   .\desktop\build.ps1 [-SkipTests] [-Clean] [-Python C:\Path\python.exe]
#  or double-click desktop\build.bat
# =============================================================================
param(
    [switch]$SkipTests,
    [switch]$Clean,
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$BuildRoot = Join-Path $env:LOCALAPPDATA "MachineMedic-build"
$Venv = Join-Path $BuildRoot "venv"
$Work = Join-Path $BuildRoot "work"
$Dist = Join-Path $Here "dist"

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

# Windows PowerShell 5.1 turns every stderr line of a native program into an error record (and, with
# ErrorActionPreference=Stop, into an exception) as soon as the output is redirected.  pip and PyInstaller
# log to stderr, so run native commands with "Continue", print their output as text, and check the exit code.
function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object { Write-Host "$_" }
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $old
    }
}

# ---- find a Python 3.10+ -----------------------------------------------------
function Find-Python {
    if ($Python) { return $Python }
    foreach ($cand in @("py -3.13", "py -3.12", "py -3.11", "py -3.10", "python")) {
        $parts = $cand.Split(" ")
        try {
            $v = & $parts[0] $parts[1..($parts.Length - 1)] -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $v) {
                $mm = $v.Trim().Split(".")
                if ([int]$mm[0] -eq 3 -and [int]$mm[1] -ge 10) { return $cand }
            }
        } catch { }
    }
    throw "Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ (tick 'Add to PATH')."
}

if ($Clean -and (Test-Path $BuildRoot)) {
    Step "Removing $BuildRoot"
    Remove-Item -Recurse -Force $BuildRoot
}

$py = Find-Python
Step "Python: $py"
$VenvPy = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Step "Creating the build environment in $Venv"
    New-Item -ItemType Directory -Force $BuildRoot | Out-Null
    $parts = $py.Split(" ")
    & $parts[0] $parts[1..($parts.Length - 1)] -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "venv creation failed" }
}

Step "Installing the pinned packages (desktop\requirements-build.txt)"
$rc = Invoke-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-q", "--upgrade", "pip")
$rc = Invoke-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-q", "-r",
                              (Join-Path $Here "requirements-build.txt"))
if ($rc -ne 0) { throw "pip install failed" }

if (-not $SkipTests) {
    Step "Running the tests (desktop\tests and tools\test_mmproto.py)"
    $rc = Invoke-Native $VenvPy @("-I", (Join-Path $Here "tests\run_all.py"))
    if ($rc -ne 0) { throw "tests failed (use -SkipTests to build anyway)" }
}

Step "Building MachineMedic.exe"
$rc = Invoke-Native $VenvPy @("-m", "PyInstaller", (Join-Path $Here "MachineMedic.spec"), "--noconfirm", "--clean",
                              "--log-level", "WARN", "--distpath", $Dist, "--workpath", $Work)
if ($rc -ne 0) { throw "PyInstaller failed" }

$Exe = Join-Path $Dist "MachineMedic.exe"
Step "Self-check of the built program (imports, pages, demo, Test Bench streaming)"
$Report = Join-Path $BuildRoot "selfcheck.json"
if (Test-Path $Report) { Remove-Item $Report }
$p = Start-Process -FilePath $Exe -ArgumentList @("--selfcheck", "`"$Report`"") -PassThru -Wait
if ($p.ExitCode -ne 0 -or -not (Test-Path $Report)) {
    if (Test-Path $Report) { Get-Content $Report }
    throw "the self-check of MachineMedic.exe failed (exit $($p.ExitCode))"
}
$size = [math]::Round((Get-Item $Exe).Length / 1MB, 1)
Write-Host "`nDone: $Exe ($size MB). Self-check passed." -ForegroundColor Green
