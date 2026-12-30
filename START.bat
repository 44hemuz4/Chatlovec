@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set OMP_NUM_THREADS=1
set OPENBLAS_NUM_THREADS=1
set MKL_NUM_THREADS=1
if not exist ".venv\Scripts\pythonw.exe" goto install
fc /b requirements.txt ".venv\requirements-installed.txt" >nul 2>&1
if errorlevel 1 goto install
if not exist "models\vosk-model-small-ru-0.22\am\final.mdl" goto install
if not exist "models\vosk-model-small-ru-0.22\conf\model.conf" goto install
".venv\Scripts\python.exe" -c "import vosk,sounddevice,tkinter" >nul 2>&1
if errorlevel 1 goto install
goto run
:install
call INSTALL.bat auto
if errorlevel 1 exit /b 1
:run
start "" ".venv\Scripts\pythonw.exe" "%~dp0app.py"
