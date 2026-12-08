@echo off
rem SARLink-Start for Windows. Double-click it. Options: --help
setlocal EnableExtensions
cd /d "%~dp0"
set "PYEXE="
if exist "%~dp0backend\.venv\Scripts\python.exe" set "PYEXE=%~dp0backend\.venv\Scripts\python.exe"
if not defined PYEXE if exist "%~dp0nodes\.venv\Scripts\python.exe" set "PYEXE=%~dp0nodes\.venv\Scripts\python.exe"
if not defined PYEXE (
  echo SARLink is not set up on this computer yet. Run SARLink-Setup.exe ^(or SARLink-Setup.bat^) first.
  pause
  exit /b 1
)
"%PYEXE%" "%~dp0installer\sarlink_launcher.py" start --no-pause %*
set "CODE=%ERRORLEVEL%"
echo.
pause
exit /b %CODE%
