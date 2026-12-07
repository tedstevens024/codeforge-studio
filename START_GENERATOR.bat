@echo off
setlocal
title CodeForge Studio
rem Runs from whatever folder this file is in.
cd /d "%~dp0"

set "CHECK=import fastapi, uvicorn, multipart, numpy, PIL, scipy"

rem 1) Prefer a Python that already has everything CodeForge needs.
set "PY="
for %%C in ("python" "py -3.12" "py -3.13" "py -3") do if not defined PY call :has_deps %%~C
if defined PY goto run

rem 2) Otherwise take the first working Python 3.10+ and install the packages into it.
for %%C in ("python" "py -3") do if not defined PY call :works %%~C
if not defined PY (
  echo.
  echo  Python 3.10 or newer was not found.
  echo  Install it from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" during setup, then run this file again.
  echo.
  pause
  exit /b 1
)
echo First run: installing the Python packages CodeForge needs into %PY% ...
%PY% -m pip install -r requirements.txt
%PY% -c "%CHECK%" >nul 2>nul
if errorlevel 1 (
  echo.
  echo  Installing packages failed. Check your internet connection and try again,
  echo  or run:  %PY% -m pip install -r requirements.txt
  pause
  exit /b 1
)

:run
if not defined CODEFORGE_PORT set "CODEFORGE_PORT=8787"
echo Starting CodeForge Studio at http://127.0.0.1:%CODEFORGE_PORT% ...
echo Keep this window open while you use CodeForge. Close it to stop the studio.
start "" /b cmd /c "timeout /t 3 /nobreak >nul & start "" http://127.0.0.1:%CODEFORGE_PORT%"
%PY% server.py --port %CODEFORGE_PORT%
echo.
echo CodeForge stopped.
pause
exit /b 0

:has_deps
%* -c "%CHECK%" >nul 2>nul && set "PY=%*"
exit /b 0

:works
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=%*"
exit /b 0
