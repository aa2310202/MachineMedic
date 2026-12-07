@echo off
rem ============================================================================
rem  MachineMedic - firmware\tests\ui_snapshots\build.bat
rem  Builds the OLED / TFT snapshot program with MSVC (Visual Studio 2017+ or
rem  the "Build Tools for Visual Studio", C++ workload), runs it twice (OLED,
rem  then the 1.44" TFT) and converts the frames to PNG (Python 3 + Pillow).
rem
rem  Usage:  build.bat [--docs]
rem          --docs   also refresh docs\images\oled\*.png and docs\images\tft\*.png
rem  Environment:
rem    U8G2_SRC      the U8g2 Arduino library's src folder
rem                  (default %USERPROFILE%\Documents\Arduino\libraries\U8g2\src)
rem    MM_BUILD_DIR  output folder (default firmware\tests\out\ui_snapshots,
rem                  git-ignored)
rem  Exit code: 0 = built, all UI checks passed, PNGs written.
rem
rem  SPDX-License-Identifier: MIT
rem ============================================================================
setlocal enableextensions
set "HERE=%~dp0."
for %%I in ("%HERE%\..\..") do set "FW=%%~fI"
for %%I in ("%FW%\..") do set "ROOT=%%~fI"
if "%U8G2_SRC%"=="" set "U8G2_SRC=%USERPROFILE%\Documents\Arduino\libraries\U8g2\src"
if "%MM_BUILD_DIR%"=="" (set "OUT=%FW%\tests\out\ui_snapshots") else (set "OUT=%MM_BUILD_DIR%")
if not exist "%U8G2_SRC%\U8g2lib.h" (
  echo build.bat: U8g2 not found in "%U8G2_SRC%" - set U8G2_SRC to the library's src folder
  exit /b 2
)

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
if not exist "%OUT%\u8g2" mkdir "%OUT%\u8g2"
if not exist "%OUT%\obj" mkdir "%OUT%\obj"
if not exist "%OUT%\pbm" mkdir "%OUT%\pbm"
if not exist "%OUT%\ppm" mkdir "%OUT%\ppm"
rem U8g2's C core, once.  ARDUINO must match the C++ side: it changes u8x8_t.
if not exist "%OUT%\u8g2\u8g2.lib" (
  echo Compiling U8g2 ...
  pushd "%OUT%\u8g2"
  cl /nologo /c /O1 /W0 /MP /DARDUINO=10819 /I"%U8G2_SRC%" "%U8G2_SRC%\clib\*.c" >build.log 2>&1
  if errorlevel 1 (type build.log & popd & echo U8G2 BUILD FAILED & exit /b 1)
  lib /nologo /OUT:u8g2.lib *.obj >>build.log
  popd
)
set "SRC=%FW%\MachineMedic\src"
echo Building ui_snapshots.exe ...
cl /nologo /O1 /EHsc /std:c++14 /W3 /utf-8 /MP /D_USE_MATH_DEFINES /D_CRT_SECURE_NO_WARNINGS /DARDUINO=10819 ^
   /I"%HERE%\shim" /I"%U8G2_SRC%" ^
   "%SRC%\ui\*.cpp" "%SRC%\drivers\Display.cpp" "%SRC%\core\Settings.cpp" "%SRC%\core\SettingsRecord.cpp" ^
   "%SRC%\analysis\*.cpp" "%SRC%\dsp\*.cpp" "%HERE%\host_fakes.cpp" "%HERE%\snapshots.cpp" ^
   /Fe:"%OUT%\ui_snapshots.exe" /Fo:"%OUT%\obj\\" /link "%OUT%\u8g2\u8g2.lib" >"%OUT%\build.log"
if errorlevel 1 (type "%OUT%\build.log" & echo BUILD FAILED & exit /b 1)
findstr /R /C:"warning C[0-9]" "%OUT%\build.log"

"%OUT%\ui_snapshots.exe" "%OUT%\pbm"
if errorlevel 1 exit /b 1
"%OUT%\ui_snapshots.exe" "%OUT%\ppm" --tft
if errorlevel 1 exit /b 1
if "%1"=="--docs" (
  python "%HERE%\make_png.py" "%OUT%\pbm" "%OUT%\png" --docs "%ROOT%\docs\images\oled"
  if errorlevel 1 exit /b 1
  python "%HERE%\make_png.py" "%OUT%\ppm" "%OUT%\png_tft" --docs "%ROOT%\docs\images\tft"
) else (
  python "%HERE%\make_png.py" "%OUT%\pbm" "%OUT%\png"
  if errorlevel 1 exit /b 1
  python "%HERE%\make_png.py" "%OUT%\ppm" "%OUT%\png_tft"
)
exit /b %errorlevel%
