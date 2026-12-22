@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "VENV_DIR=%~dp0.venv"
set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"
set "SETUP_MARKER=%VENV_DIR%\requirements-installed"

if not exist "%VENV_PYTHON%" (
  echo Creating virtual environment...
  python -m venv "%VENV_DIR%" >nul 2>nul
  if errorlevel 1 py -3 -m venv "%VENV_DIR%"
  if errorlevel 1 (
    echo Failed to create the virtual environment. Install Python 3 and try again.
    pause
    exit /b 1
  )
)

if not exist "%SETUP_MARKER%" (
  echo Installing requirements...
  "%VENV_PYTHON%" -m pip install -r "%~dp0requirements.txt"
  if errorlevel 1 (
    echo Failed to install requirements.
    pause
    exit /b 1
  )
  type nul > "%SETUP_MARKER%"
)

"%VENV_PYTHON%" app.py %*
if errorlevel 1 pause
