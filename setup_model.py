"""Install the pinned Russian Vosk model, with verified fallback mirrors."""
import hashlib
import http.client
import re
import shutil
import stat
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT=Path(__file__).resolve().parent
NAME='vosk-model-small-ru-0.22'
DIR=ROOT/'models'
TARGET=DIR/NAME
ARCHIVE=NAME+'.zip'
# Matching SHA-256 published by independent Hugging Face and GitHub mirrors.
SHA256='961d5ff98a17f4aa6de69864d0aa71fa5bac682301d2b5d17a3f24c5c99a46d4'
SOURCES=(
    ('GitHub', 'https://github.com/BartekReterski/VoskModels/releases/download/v1/'+ARCHIVE),
    ('Vosk', 'https://alphacephei.com/vosk/models/'+ARCHIVE),
    ('Hugging Face', 'https://huggingface.co/rhasspy/vosk-models/resolve/e7ac2109d134b5f2404ba95389b2fb51916d4cab/ru/'+ARCHIVE),
)
MAX_ARCHIVE=60*1024*1024
MAX_EXTRACTED=300*1024*1024

def model_ready(target=TARGET):
    target=Path(target)
    return all((target/p).is_file() for p in ('am/final.mdl','conf/model.conf','graph/HCLr.fst','graph/Gr.fst'))

def cancelled(stop):
    if stop and stop.is_set(): raise InterruptedError('Загрузка отменена.')

def verify(archive,stop=None):
    if archive.stat().st_size>MAX_ARCHIVE: raise ValueError('Архив модели слишком большой.')
    digest=hashlib.sha256()
    with archive.open('rb') as f:
        while chunk:=f.read(256*1024):
            cancelled(stop);digest.update(chunk)
    if digest.hexdigest()!=SHA256: raise ValueError('Контрольная сумма SHA-256 архива модели не совпадает.')

def fetch(url,archive,progress,stop=None):
    req=urllib.request.Request(url,headers={'User-Agent':'ChatLovec/1.1.1'})
    with urllib.request.urlopen(req,timeout=12) as response,archive.open('wb') as out:
        total=int(response.headers.get('Content-Length') or 0)
        if total>MAX_ARCHIVE: raise ValueError('Ответ сервера слишком большой.')
        got=0
        while chunk:=response.read(256*1024):
            cancelled(stop)
            before=got;got+=len(chunk)
            if got>MAX_ARCHIVE: raise ValueError('Ответ сервера слишком большой.')
            out.write(chunk)
            if got//(2*1024*1024)!=before//(2*1024*1024):
                progress(f'Загрузка модели: {got/1024/1024:.0f} / 44 МБ')
    verify(archive,stop)

def extract(archive,work,stop=None):
    seen=set()
    with zipfile.ZipFile(archive) as z:
        if sum(x.file_size for x in z.infolist())>MAX_EXTRACTED: raise ValueError('Модель слишком большая.')
        for info in z.infolist():
            cancelled(stop)
            name=info.filename.removesuffix('/')
            parts=name.split('/')
            if (not parts or parts[0]!=NAME or any(not p or p in ('.','..') or not re.fullmatch(r'[A-Za-z0-9_.-]+',p) or p.endswith('.') or p.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))} for p in parts)
                    or name.casefold() in seen or stat.S_ISLNK(info.external_attr>>16)):
                raise ValueError('Небезопасный путь в архиве модели.')
            seen.add(name.casefold())
            target=work.joinpath(*PurePosixPath(name).parts)
            if info.is_dir():target.mkdir(parents=True,exist_ok=True)
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(info) as source,target.open('wb') as out:
                    while chunk:=source.read(256*1024):
                        cancelled(stop);out.write(chunk)
    if not model_ready(work/NAME): raise ValueError('Архив не содержит полной модели Vosk.')

def install_model(root=ROOT,progress=print,stop=None):
    root=Path(root);directory=root/'models';target=directory/NAME
    if model_ready(target):
        progress('Русская модель уже установлена.');return target
    directory.mkdir(exist_ok=True)
    cancelled(stop)
    # Keep manual source archives (the user's files) untouched.
    local=next((p for p in (root/ARCHIVE,directory/ARCHIVE) if p.is_file()),None)
    with tempfile.TemporaryDirectory(prefix='.model-install-',dir=directory) as tmp:
        work=Path(tmp);archive=work/ARCHIVE
        if local:
            progress('Проверяем локальный ZIP модели…')
            verify(local,stop);archive=local
        else:
            errors=[]
            for label,url in SOURCES:
                cancelled(stop);progress(f'Скачиваем модель: {label}…')
                try:
                    fetch(url,archive,progress,stop);break
                except InterruptedError: raise
                except (OSError,ValueError,http.client.HTTPException) as e:
                    errors.append(f'{label}: {e}')
                    archive.unlink(missing_ok=True)
                    progress(f'{label} недоступен. Пробуем другой источник…')
            else:
                raise RuntimeError('Не удалось скачать модель. Скачайте ZIP вручную, положите рядом с START.bat и снова включите распознавание. '+ '; '.join(errors))
        cancelled(stop);progress('Проверяем и распаковываем модель…')
        extract(archive,work,stop);cancelled(stop)
        # Only replace an incomplete prior installation, preserving it if rename fails.
        backup=work/'previous'
        if target.is_symlink() or (hasattr(target,'is_junction') and target.is_junction()):
            raise ValueError('Каталог модели является ссылкой.')
        if target.exists(): target.rename(backup)
        try: (work/NAME).rename(target)
        except BaseException:
            if backup.exists(): backup.rename(target)
            raise
        progress('Русская модель установлена.')
        return target

if __name__=='__main__':
    try: install_model()
    except Exception as e:
        print(str(e));raise SystemExit(1)
