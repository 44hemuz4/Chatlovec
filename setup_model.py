"""One-time verified TLS download; no network during recognition."""
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
NAME='vosk-model-small-ru-0.22'
DIR=ROOT/'models'
TARGET=DIR/NAME
URL='https://alphacephei.com/vosk/models/'+NAME+'.zip'
if (TARGET/'am'/'final.mdl').is_file() and (TARGET/'conf'/'model.conf').is_file():
    print('Russian speech model already installed.')
    sys.exit(0)
DIR.mkdir(exist_ok=True)
archive=DIR/(NAME+'.zip.part')
temp=DIR/'_installing'
try:
    print('Downloading Russian speech model (about 45 MB)...',flush=True)
    with urllib.request.urlopen(URL,timeout=60) as response,archive.open('wb') as out:
        total=int(response.headers.get('Content-Length') or 0)
        got=0
        while block:=response.read(1024*256):
            out.write(block);got+=len(block)
            if got//(1024*1024)!=(got-len(block))//(1024*1024):
                print(f'\r{got/1024/1024:.0f} MB'+(f' / {total/1024/1024:.0f} MB' if total else ''),end='',flush=True)
            if got>150*1024*1024: raise RuntimeError('Unexpected archive size')
    print('\nExtracting...')
    shutil.rmtree(temp,ignore_errors=True);temp.mkdir()
    with zipfile.ZipFile(archive) as z:
        if sum(x.file_size for x in z.infolist())>300*1024*1024: raise RuntimeError('Unexpected extracted size')
        for info in z.infolist():
            p=Path(info.filename)
            if p.is_absolute() or '..' in p.parts or not p.parts or p.parts[0]!=NAME:
                raise RuntimeError('Unexpected archive entry')
        z.extractall(temp)
    if not (temp/NAME/'am'/'final.mdl').is_file() or not (temp/NAME/'conf'/'model.conf').is_file():
        raise RuntimeError('Incomplete model')
    if TARGET.exists(): shutil.rmtree(TARGET)
    (temp/NAME).rename(TARGET)
    print('Model installed.')
finally:
    archive.unlink(missing_ok=True)
    shutil.rmtree(temp,ignore_errors=True)
