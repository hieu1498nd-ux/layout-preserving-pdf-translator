@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if not exist "backend\.venv\Scripts\python.exe" (
    set "UV_EXE="
    where uv >nul 2>nul && for /f "delims=" %%U in ('where uv') do set "UV_EXE=%%U"
    if not defined UV_EXE if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
    if not defined UV_EXE if exist "%LOCALAPPDATA%\uv\uv.exe" set "UV_EXE=%LOCALAPPDATA%\uv\uv.exe"

    if not defined UV_EXE (
        echo Installing uv package manager...
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
        if not defined UV_EXE if exist "%LOCALAPPDATA%\uv\uv.exe" set "UV_EXE=%LOCALAPPDATA%\uv\uv.exe"
    )

    if defined UV_EXE (
        echo Creating Python 3.12 virtual environment with uv...
        "%UV_EXE%" --directory backend venv --python 3.12 .venv
        "%UV_EXE%" --directory backend pip install -e .
    ) else (
        echo uv not found; falling back to system Python...
        python -c "import sys" >nul 2>nul
        if errorlevel 1 (
            echo ERROR: Python was not found. Run installers\Install-PDF-Translator-Windows.bat instead.
            pause
            exit /b 1
        )
        python -m venv backend\.venv
        backend\.venv\Scripts\python.exe -m pip install --upgrade pip
        backend\.venv\Scripts\python.exe -m pip install -e backend
    )
)

"backend\.venv\Scripts\python.exe" run_local.py %*
pause
