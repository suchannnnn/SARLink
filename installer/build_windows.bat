@echo off
rem Rebuild SARLink-Setup.exe on Windows 10/11. Double-click, or run from a terminal.
rem Needs Python 3.11+ from python.org. Output: SARLink-Setup.exe in the project root.
setlocal
cd /d "%~dp0.."
set "PY=py -3.12"
%PY% -c "import sys" >nul 2>&1 || set "PY=python"
%PY% -m pip install --disable-pip-version-check -r installer\requirements-build.txt || goto fail
%PY% -m PyInstaller --noconfirm --clean --onefile --console --name SARLink-Setup ^
  --paths installer --distpath . --workpath installer\build --specpath installer\build ^
  --version-file ..\windows\version_info.txt installer\sarlink_setup.py || goto fail
SARLink-Setup.exe --version
echo.
echo Built SARLink-Setup.exe in %CD%
pause
exit /b 0
:fail
echo.
echo [FAIL] Build failed - see the messages above.
pause
exit /b 1
