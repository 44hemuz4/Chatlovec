"""One-process, console-free entry point for the installed desktop shortcut."""
import os
from pathlib import Path
import runpy
import sys

ROOT=Path(__file__).resolve().parents[1]

def dependencies_ready(root=ROOT):
    try:
        if (root/"requirements.txt").read_bytes()!=(root/".venv"/"requirements-installed.txt").read_bytes():
            return False
        # Probe packages without a second interpreter; no image dependencies.
        import tkinter, vosk, sounddevice
        return True
    except (ImportError,OSError,RuntimeError):
        return False

def main():
    os.chdir(ROOT)
    os.environ.update(PYTHONUTF8="1",OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1")
    if not dependencies_ready():
        # Show setup in a normal console so errors and consent are visible.
        os.startfile(str(ROOT/"START.bat"))
        return
    sys.path.insert(0,str(ROOT))
    # No parent launcher remains in the background. app.py keeps its original
    # instance lock, close handler and update/exit safeguards.
    runpy.run_path(str(ROOT/"app.py"),run_name="__main__")

if __name__=="__main__":
    main()
