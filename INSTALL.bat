@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
title ChatLovec - installation
echo ChatLovec - Windows x64 setup
if exist ".venv\Scripts\python.exe" goto dependencies
py -3.12 -c "import struct,tkinter; assert struct.calcsize('P')==8" >nul 2>&1
if not errorlevel 1 goto makeenv
echo Python 3.12 x64 is needed. Your other Python installs will not be removed.
choice /C YN /M "Install Python 3.12 via Windows Package Manager"
if errorlevel 2 goto fail
winget install --id Python.Python.3.12 --exact --architecture x64 --accept-package-agreements --accept-source-agreements
if errorlevel 1 goto fail
py -3.12 -c "import struct,tkinter; assert struct.calcsize('P')==8" >nul 2>&1
if errorlevel 1 (
  echo Please close this window and launch INSTALL.bat again.
  goto fail
)
:makeenv
py -3.12 -m venv ".venv"
if errorlevel 1 goto fail
:dependencies
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" setup_model.py
if errorlevel 1 goto fail
copy /Y requirements.txt ".venv\requirements-installed.txt" >nul
if errorlevel 1 goto fail
echo Installation complete. Run START.bat.
if /I "%~1"=="auto" exit /b 0
pause
exit /b 0
:fail
echo Installation incomplete. Review the error above and try again.
pause
exit /b 1
