@echo off
rem ============================================================================
rem  MachineMedic - run_tests.bat
rem  Builds and runs the host unit tests with MSVC (Visual Studio 2017+ or the
rem  "Build Tools for Visual Studio", C++ workload).  Same sources as
rem  run_tests.sh: src\dsp\*.cpp + src\analysis\*.cpp +
rem  src\core\SettingsRecord.cpp + tests\*.cpp (ui_snapshots\ is not part of
rem  the test binary).
rem
rem  Usage:  firmware\tests\run_tests.bat [runner args]   (from any directory)
rem          runner args: -l list, -q quiet, substrings select tests
rem  Uses cl.exe from PATH (Developer Command Prompt) or locates vcvars64.bat
rem  with vswhere.  Output: firmware\tests\out\ (git-ignored) or %MM_BUILD_DIR%.
rem  Exit code: that of the runner (0 = all passed).
rem
rem  SPDX-License-Identifier: MIT
rem ============================================================================
setlocal enableextensions

rem %~dp0 ends with "\"; keep paths without a trailing backslash before a
rem closing quote (cl.exe would read \" as an escaped quote).
set "HERE=%~dp0."
for %%I in ("%HERE%\..") do set "FW=%%~fI"
if "%MM_BUILD_DIR%"=="" (set "OUT=%HERE%\out") else (set "OUT=%MM_BUILD_DIR%")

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
  echo run_tests.bat: MSVC not found - install the Visual Studio Build Tools ^(C++ workload^)
  echo               or run from a "x64 Native Tools Command Prompt".
  exit /b 2
)
call "%VCVARS%" >nul

:build
if not exist "%OUT%" mkdir "%OUT%"
echo Building with MSVC -^> %OUT%\mm_tests.exe
cl /nologo /O2 /EHsc /std:c++14 /W3 /utf-8 /D_USE_MATH_DEFINES /D_CRT_SECURE_NO_WARNINGS ^
   /I"%FW%\MachineMedic" /I"%HERE%" ^
   "%FW%\MachineMedic\src\dsp\*.cpp" "%FW%\MachineMedic\src\analysis\*.cpp" ^
   "%FW%\MachineMedic\src\core\SettingsRecord.cpp" "%HERE%\*.cpp" ^
   /Fe:"%OUT%\mm_tests.exe" /Fo:"%OUT%\\" >"%OUT%\build.log"
if errorlevel 1 (
  type "%OUT%\build.log"
  echo BUILD FAILED
  exit /b 1
)
findstr /R /C:"warning C[0-9]" "%OUT%\build.log"

"%OUT%\mm_tests.exe" %*
exit /b %errorlevel%
