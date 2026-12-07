@echo off
rem SPDX-License-Identifier: MIT
rem Builds desktop\dist\MachineMedic.exe. Double-click, or run from a terminal:
rem   desktop\build.bat [-SkipTests] [-Clean]
rem See build.ps1 for details (the build environment lives in %LOCALAPPDATA%\MachineMedic-build).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" %*
set ERR=%ERRORLEVEL%
if not "%ERR%"=="0" echo. & echo Build FAILED (exit %ERR%).
rem keep the window open when started by double-click
echo %cmdcmdline% | find /i "%~0" >nul
if not errorlevel 1 pause
exit /b %ERR%
