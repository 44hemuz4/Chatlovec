import hashlib,json,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import updater as u

def manifest(version,files):
    return json.dumps({'version':version,'files':{n:hashlib.sha256(v).hexdigest() for n,v in files.items()}}).encode()
def populate(root,version,files):
    for name,data in files.items():
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
    (root/u.VERSION_FILE).write_bytes(manifest(version,files))

class Updates(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.old={name:b'old' for name in u.ROOT_FILES}
        self.old['overlay/index.html']=b'old'
        self.old['assets/old.txt']=b'deprecated'
        self.old['assets/edited.txt']=b'original'
        self.new={name:b'new' for name in u.ROOT_FILES}
        self.new['overlay/index.html']=b'new'
    def tearDown(self): self.temp.cleanup()
    def test_check_published_ref(self):
        root=self.base
        populate(root,'1.1.0',self.old)
        sha='a'*40
        replies=[json.dumps({'tag_name':'v1.2.0','body':'patch'}).encode(),json.dumps({'object':{'type':'commit','sha':sha}}).encode(),manifest('1.2.0',self.new)]
        with patch.object(u,'get',side_effect=replies) as get:
            result=u.check(root)
        self.assertEqual(result,(sha,replies[2],'1.2.0','patch'))
        self.assertIn('/releases/latest',get.call_args_list[0].args[0])
    def test_invalid_paths(self):
        for path in ('../app.py','models/a','settings.json','.venv/a','assets/../app.py','assets/NUL.txt','assets/.bad'):
            self.assertFalse(u.valid_path(path),path)
    def test_stage_zip(self):
        raw=manifest('1.2.0',self.new)
        archive=self.base/'source.zip'
        with zipfile.ZipFile(archive,'w') as z:
            for name,data in self.new.items(): z.writestr('repo/'+name,data)
            z.writestr('repo/version.json',raw)
            z.writestr('repo/settings.json',b'unsafe')
        stage=self.base/'stage';stage.mkdir()
        u.stage_archive(archive,raw,stage)
        self.assertEqual((stage/'app.py').read_bytes(),b'new')
        self.assertFalse((stage/'settings.json').exists())
        with zipfile.ZipFile(archive,'a') as z:z.writestr('repo/other.txt',b'x')
        with self.assertRaises(ValueError):u.stage_archive(archive,manifest('1.2.0',{**self.new,'app.py':b'corrupt'}),stage)
    def test_install_preservation_and_cleanup(self):
        root=self.base/'root';stage=self.base/'stage';root.mkdir();stage.mkdir()
        populate(root,'1.1.0',self.old);populate(stage,'1.2.0',self.new)
        for name,value in [('settings.json',b'settings'),('models/model',b'model'),('.venv/file',b'python'),('assets/edited.txt',b'user edit')]:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(value)
        u.install(root,stage,self.base/'backup')
        self.assertEqual(u.local_version(root),'1.2.0')
        self.assertEqual((root/'settings.json').read_bytes(),b'settings')
        self.assertEqual((root/'models/model').read_bytes(),b'model')
        self.assertEqual((root/'.venv/file').read_bytes(),b'python')
        self.assertEqual((root/'assets/edited.txt').read_bytes(),b'user edit')
        self.assertFalse((root/'assets/old.txt').exists())
    def test_rollback(self):
        root=self.base/'root';stage=self.base/'stage';root.mkdir();stage.mkdir()
        populate(root,'1.1.0',self.old);populate(stage,'1.2.0',self.new)
        original=u.os.replace
        count=0
        def fail_second(src,dst):
            nonlocal count
            count+=1
            if count==2:raise OSError('simulated')
            original(src,dst)
        with patch.object(u.os,'replace',side_effect=fail_second),self.assertRaises(OSError):
            u.install(root,stage,self.base/'backup')
        self.assertEqual(u.local_version(root),'1.1.0')
        for n,b in self.old.items():self.assertEqual((root/n).read_bytes(),b)

class PreviewUpdates(unittest.TestCase):
    def test_select_latest_preview(self):
        def release(n, pre=True):
            tag=f"go-preview-{n}"; name=f"{u.PREVIEW_DIR}-preview{n}-windows-x64.zip"
            base=f"https://github.com/{u.REPO}/releases/download/{tag}/"
            return {"tag_name":tag,"prerelease":pre,"draft":False,"assets":[{"name":name,"browser_download_url":base+name,"size":123},{"name":name+".sha256","browser_download_url":base+name+".sha256","size":100}]}
        with patch.object(u,"get",return_value=json.dumps([release(1),release(2),release(3,False)]).encode()):
            result=u.check(channel="beta")
        self.assertEqual(result[2],"go-preview-2")
    def test_preview_install_separate(self):
        with tempfile.TemporaryDirectory() as d:
            base=__import__('pathlib').Path(d); root=base/"root"; root.mkdir(); work=base/"work"; work.mkdir();stage=work/"stage";stage.mkdir()
            (root/"app.py").write_text("stable");(root/"settings.json").write_text('{"theme":"dark","token":"private"}')
            z=base/"preview.zip"
            with zipfile.ZipFile(z,"w") as a: a.writestr(u.PREVIEW_DIR+"/"+u.PREVIEW,b"MZ"+b"x"*2048)
            u.unpack_preview(z,stage); (work/"beta.json").write_text('{"tag":"go-preview-1"}')
            exe=u.install_preview(root,work)
            self.assertEqual(exe.parent.parent.name,"beta"); self.assertEqual((root/"app.py").read_text(),"stable")
            self.assertNotIn("token",json.loads((exe.parent/"settings-go.json").read_text()))
            self.assertEqual(u.install_preview(root,work),exe)
    def test_preview_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            base=__import__('pathlib').Path(d); z=base/"preview.zip"; stage=base/"stage";stage.mkdir()
            with zipfile.ZipFile(z,"w") as a: a.writestr(u.PREVIEW_DIR+"/assets/../../evil",b"bad")
            with self.assertRaises(ValueError):u.unpack_preview(z,stage)
if __name__=="__main__": unittest.main()
