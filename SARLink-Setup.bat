@echo off
rem SARLink-Setup for Windows 10/11 (fallback for SARLink-Setup.exe). Double-click it.
rem Options are passed through, e.g.  SARLink-Setup.bat --role dev   or   --dry-run   or   --help
setlocal EnableExtensions
cd /d "%~dp0"
set "PYEXE="
set "PYARG="

rem --- find any Python 3.8+ to run the installer (the installer itself installs 3.11+ for SARLink)
rem     Each candidate is checked with WHERE first, then tested; "if not errorlevel 1" is used instead
rem     of && so a missing command can never be mistaken for a working one.
where py >nul 2>&1
if not errorlevel 1 (
  for %%V in (3.13 3.12 3.11 3.10 3.9 3.8) do (
    if not defined PYEXE (
      py -%%V -c "import sys" >nul 2>&1
      if not errorlevel 1 (
        set "PYEXE=py"
        set "PYARG=-%%V"
      )
    )
  )
)
if not defined PYEXE (
  where python >nul 2>&1
  if not errorlevel 1 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>&1
    if not errorlevel 1 set "PYEXE=python"
  )
)
if not defined PYEXE (
  for %%D in (Python313 Python312 Python311) do (
    if not defined PYEXE if exist "%LocalAppData%\Programs\Python\%%D\python.exe" set "PYEXE=%LocalAppData%\Programs\Python\%%D\python.exe"
  )
)
if not defined PYEXE (
  echo.
  echo Python was not found. SARLink-Setup can install Python 3.12 with winget.
  choice /C YN /M "Install Python 3.12 now"
  if errorlevel 2 goto nopython
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PYEXE=%LocalAppData%\Programs\Python\Python312\python.exe"
)
if not defined PYEXE goto nopython

"%PYEXE%" %PYARG% "%~dp0installer\sarlink_setup.py" --no-pause %*
set "CODE=%ERRORLEVEL%"
echo.
pause
exit /b %CODE%

:nopython
echo.
echo [FAIL] Python 3 is not available.
echo   -^> Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),
echo      then double-click SARLink-Setup.bat again. Or use SARLink-Setup.exe, which needs no Python.
pause
exit /b 1
