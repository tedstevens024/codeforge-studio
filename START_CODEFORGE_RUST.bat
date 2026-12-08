@echo off
setlocal
cd /d "%~dp0"
set "ROOT=%CD%"

set "PORT=8790"
set "CODEFORGE_PORT=8790"
set "CODEFORGE_HOST=127.0.0.1"
set "CODEFORGE_BASE_DIR=%ROOT%"
set "CODEFORGE_OUTPUT_DIR=%ROOT%\output"
set "CODEFORGE_LEVELS_DIR=%ROOT%\levels"
set "CODEFORGE_WORKSPACES_DIR=%ROOT%\workspaces"
set "CODEFORGE_AI_SETTINGS=%ROOT%\ai_settings.json"
set "PYTHONIOENCODING=utf-8"

set "RUST_BIN=%ROOT%\rust\app\target\release\run_original.exe"
if not exist "%RUST_BIN%" set "RUST_BIN=%ROOT%\rust\app\target\debug\run_original.exe"

if not exist "%RUST_BIN%" (
  echo [CodeForge Rust] Building Rust server binary...
  set "CARGO_HTTP_CHECK_REVOKE=false"
  cargo build --manifest-path "%ROOT%\rust\app\Cargo.toml"
  if errorlevel 1 (
    echo [CodeForge Rust] Build failed!
    pause
    exit /b 1
  )
  set "RUST_BIN=%ROOT%\rust\app\target\debug\run_original.exe"
)

echo.
echo ========================================================================
echo   CodeForge Studio Pro (Rust Edition)
echo   URL:  http://127.0.0.1:%PORT%
echo   Root: %ROOT%
echo   (Dedicated port %PORT% - will not conflict with Python Studio on 8787)
echo ========================================================================
echo.

start "" cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:%PORT%"
"%RUST_BIN%"
if errorlevel 1 pause
