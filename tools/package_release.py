"""Generate/check manifest and package a release without user data."""
import argparse, hashlib, json, re, sys, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from updater import valid_path,version_tuple,parse_manifest,VERSION_FILE

def files():
    paths=[p for p in ROOT.iterdir() if p.is_file()]
    for folder in ('overlay','assets','docs','tests','tools','vendor'):
        base=ROOT/folder
        if base.is_dir(): paths.extend(p for p in base.rglob('*') if p.is_file())
    return {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(paths) if not p.is_symlink() and p.suffix not in {'.pyc','.log','.zip'} and valid_path(p.relative_to(ROOT).as_posix())}

def generate(version):
    version_tuple(version)
    raw=(json.dumps({'version':version,'files':files()},ensure_ascii=False,indent=2)+'\n').encode()
    parse_manifest(raw)
    (ROOT/VERSION_FILE).write_bytes(raw)

def checked():
    raw=(ROOT/VERSION_FILE).read_bytes(); info=parse_manifest(raw)
    if info['files']!=files(): raise SystemExit('Manifest does not match project. Regenerate after edits.')
    if f'## {info["version"]} ' not in (ROOT/'CHANGELOG.md').read_text(encoding='utf-8'): raise SystemExit('Missing changelog entry.')
    return raw,info

def package(output):
    raw,info=checked();version=info['version'];output.mkdir(parents=True,exist_ok=True)
    name=f'ChatLovec_v{version}.zip';target=output/name
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        for path in info['files']: z.write(ROOT/path,'ChatLovec/'+path)
        z.writestr('ChatLovec/'+VERSION_FILE,raw)
    with zipfile.ZipFile(target) as z:
        assert z.testzip() is None
    (output/(name+'.sha256')).write_text(hashlib.sha256(target.read_bytes()).hexdigest()+'  '+name+'\n',encoding='utf-8')
    log=(ROOT/'CHANGELOG.md').read_text(encoding='utf-8')
    sections=re.split(r'(?m)^## ',log)
    notes=next('## '+sec for sec in sections[1:] if sec.startswith(version+' '))
    (output/'release-notes.md').write_text(notes.strip()+'\n',encoding='utf-8')
    print(target)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--manifest');p.add_argument('--check',action='store_true');p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.manifest:generate(a.manifest)
    if a.check:checked();print('Manifest OK')
    if a.output:package(a.output)
