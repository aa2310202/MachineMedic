@echo off
rem ============================================================================
rem  MachineMedic - firmware\tests\comms_golden\build.bat
rem  Builds the golden-frame generator with MSVC (Visual Studio 2017+ or the
rem  "Build Tools for Visual Studio", C++ workload), runs it and writes the
rem  golden frames + expected.json (see README.md).
rem
rem  Usage:  build.bat [output dir]     default: firmware\tests\comms_golden\frames
rem  Environment:
rem    MM_BUILD_DIR  object / exe folder (default firmware\tests\out\comms_golden,
rem                  git-ignored)
rem  Exit code: 0 = built, every self-check passed, files written.
rem
rem  SPDX-License-Identifier: MIT
rem ============================================================================
setlocal enableextensions
set "HERE=%~dp0."
for %%I in ("%HERE%\..\..") do set "FW=%%~fI"
for %%I in ("%FW%\..") do set "ROOT=%%~fI"
if "%MM_BUILD_DIR%"=="" (set "OUT=%FW%\tests\out\comms_golden") else (set "OUT=%MM_BUILD_DIR%")
if "%~1"=="" (set "DEST=%FW%\tests\comms_golden\frames") else (set "DEST=%~1")

where cl >nul 2>nul
if not errorlevel 1 goto build
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "VCVARS="
if exist "%VSWHERE%" (
  for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do (
    if exist "%%i\VC\Auxiliary\Build\vcvars64.bat" set "VCVARS=%%i\VC\Auxiliary\Build\vcvars64.bat"
  )
)
if not defined VCVARS (
  for %%Y in (2022 2019 2017) do (
    for %%E in (BuildTools Community Professional Enterprise) do (
      if not defined VCVARS if exist "%ProgramFiles%\Microsoft Visual Studio\%%Y\%%E\VC\Auxiliary\Build\vcvars64.bat" set "VCVARS=%ProgramFiles%\Microsoft Visual Studio\%%Y\%%E\VC\Auxiliary\Build\vcvars64.bat"
      if not defined VCVARS if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\%%Y\%%E\VC\Auxiliary\Build\vcvars64.bat" set "VCVARS=%ProgramFiles(x86)%\Microsoft Visual Studio\%%Y\%%E\VC\Auxiliary\Build\vcvars64.bat"
    )
  )
)
if not defined VCVARS (
  echo build.bat: MSVC not found - install the Visual Studio Build Tools ^(C++ workload^)
  exit /b 2
)
call "%VCVARS%" >nul

:build
if not exist "%OUT%\obj" mkdir "%OUT%\obj"
if not exist "%DEST%" mkdir "%DEST%"
set "SRC=%FW%\MachineMedic\src"
echo Building golden.exe ...
rem The comms layer, the settings registry and the analysis/DSP tables are the
rem firmware sources; only the transports (Links.cpp) and App / Acquisition /
rem storage / Power are host stand-ins (host_*.cpp).
cl /nologo /O1 /EHsc /std:c++14 /W3 /utf-8 /MP /D_USE_MATH_DEFINES /D_CRT_SECURE_NO_WARNINGS ^
   /I"%HERE%\shim" /I"%FW%\MachineMedic" /I"%HERE%" ^
   "%HERE%\golden.cpp" "%HERE%\host_links.cpp" "%HERE%\host_fakes.cpp" ^
   "%SRC%\comms\Comms.cpp" "%SRC%\comms\Commands.cpp" "%SRC%\comms\Payloads.cpp" ^
   "%SRC%\comms\JsonWriter.cpp" "%SRC%\comms\Protocol.cpp" "%SRC%\core\Settings.cpp" ^
   "%SRC%\analysis\*.cpp" "%SRC%\dsp\*.cpp" ^
   /Fe:"%OUT%\golden.exe" /Fo:"%OUT%\obj\\" >"%OUT%\build.log"
if errorlevel 1 (type "%OUT%\build.log" & echo BUILD FAILED & exit /b 1)
findstr /R /C:"warning C[0-9]" "%OUT%\build.log"

"%OUT%\golden.exe" "%DEST%"
exit /b %errorlevel%
