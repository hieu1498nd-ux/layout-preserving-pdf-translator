@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Layout-Preserving PDF Translator - Windows Installer

echo ============================================================
echo   Layout-Preserving PDF Translator - Windows Installer
echo ============================================================
echo.

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
set "APP_DIR="

if exist "%SCRIPT_DIR%\backend\pyproject.toml" (
    set "APP_DIR=%SCRIPT_DIR%"
) else if exist "%SCRIPT_DIR%\..\backend\pyproject.toml" (
    for %%I in ("%SCRIPT_DIR%\..") do set "APP_DIR=%%~fI"
)

if not defined APP_DIR (
    set "APP_DIR=%LOCALAPPDATA%\LayoutPDFTranslator\app"
    echo [1/5] Downloading application from GitHub to !APP_DIR!...
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "$ErrorActionPreference='Stop';" ^
        "$zip = Join-Path $env:TEMP 'pdf-translator-main.zip';" ^
        "$dest = Join-Path $env:LOCALAPPDATA 'LayoutPDFTranslator';" ^
        "New-Item -ItemType Directory -Force -Path $dest | Out-Null;" ^
        "Invoke-WebRequest -Uri 'https://github.com/hieu1498nd-ux/layout-preserving-pdf-translator/archive/refs/heads/main.zip' -OutFile $zip;" ^
        "$ext = Join-Path $dest 'extract_tmp';" ^
        "if (Test-Path $ext) { Remove-Item -Recurse -Force $ext };" ^
        "Expand-Archive -Path $zip -DestinationPath $ext -Force;" ^
        "$inner = Get-ChildItem $ext | Select-Object -First 1;" ^
        "if (Test-Path '!APP_DIR!') { Remove-Item -Recurse -Force '!APP_DIR!' };" ^
        "Move-Item $inner.FullName '!APP_DIR!';" ^
        "Remove-Item -Recurse -Force $ext, $zip"
    if errorlevel 1 (
        echo Failed to download repository archive. Check internet connection.
        pause
        exit /b 1
    )
) else (
    echo [1/5] Using application directory: !APP_DIR!
)

cd /d "!APP_DIR!"

echo [2/5] Checking uv package manager...
set "UV_EXE="
where uv >nul 2>nul && for /f "delims=" %%U in ('where uv') do set "UV_EXE=%%U"
if not defined UV_EXE if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV_EXE if exist "%LOCALAPPDATA%\uv\uv.exe" set "UV_EXE=%LOCALAPPDATA%\uv\uv.exe"

if not defined UV_EXE (
    echo Installing uv automatically...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
    if not defined UV_EXE if exist "%LOCALAPPDATA%\uv\uv.exe" set "UV_EXE=%LOCALAPPDATA%\uv\uv.exe"
)

if not defined UV_EXE (
    echo ERROR: Could not locate or install uv.
    pause
    exit /b 1
)
echo Using uv: "!UV_EXE!"

echo [3/5] Installing Python 3.12 and dependencies...
if not exist "backend\.venv\Scripts\python.exe" (
    "!UV_EXE!" --directory backend venv --python 3.12 .venv
    if errorlevel 1 (
        echo Failed to create Python 3.12 virtual environment.
        pause
        exit /b 1
    )
)
"!UV_EXE!" --directory backend pip install -e .
if errorlevel 1 (
    echo Failed to install Python dependencies.
    pause
    exit /b 1
)

echo [4/5] Verifying runtime packages...
"backend\.venv\Scripts\python.exe" -c "import pymupdf, argostranslate, rapidocr_onnxruntime, fastapi; print('Environment verified!')"
if errorlevel 1 (
    echo Package verification failed.
    pause
    exit /b 1
)

echo [5/5] Creating Desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$ws = New-Object -ComObject WScript.Shell;" ^
    "$desktop = [Environment]::GetFolderPath('Desktop');" ^
    "$lnk = $ws.CreateShortcut((Join-Path $desktop 'Layout PDF Translator.lnk'));" ^
    "$lnk.TargetPath = '!APP_DIR!\start_windows.bat';" ^
    "$lnk.WorkingDirectory = '!APP_DIR!';" ^
    "$lnk.Description = 'Layout-Preserving PDF Translator';" ^
    "$lnk.Save()"

echo.
echo Installation complete! Starting Layout-Preserving PDF Translator...
echo You can reopen it anytime from your Desktop shortcut: "Layout PDF Translator"
echo.
call "!APP_DIR!\start_windows.bat"
