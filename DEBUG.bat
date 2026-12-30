@echo off
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
set OMP_NUM_THREADS=1
set OPENBLAS_NUM_THREADS=1
if not exist ".venv\Scripts\python.exe" call INSTALL.bat auto
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" app.py
pause
