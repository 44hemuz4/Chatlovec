import hashlib,io,sys,tempfile,threading,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import setup_model as m

def fixture(extra=None):
    f=io.BytesIO()
    with zipfile.ZipFile(f,'w') as z:
        for path in ('am/final.mdl','conf/model.conf','graph/HCLr.fst','graph/Gr.fst'):
            z.writestr(m.NAME+'/'+path,b'fixture')
        if extra:z.writestr(extra,b'bad')
    return f.getvalue()

class SetupModel(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.data=fixture()
        self.digest=hashlib.sha256(self.data).hexdigest()
    def tearDown(self): self.temp.cleanup()
    def test_fallback_then_cached(self):
        response=io.BytesIO(self.data);response.headers={'Content-Length':str(len(self.data))}
        with patch.object(m,'SHA256',self.digest),patch.object(m.urllib.request,'urlopen',side_effect=[URLError('timeout'),response]) as fetch:
            target=m.install_model(self.root,lambda _:None)
            self.assertTrue(m.model_ready(target));self.assertEqual(fetch.call_count,2)
            m.install_model(self.root,lambda _:None);self.assertEqual(fetch.call_count,2)
    def test_all_offline(self):
        with patch.object(m.urllib.request,'urlopen',side_effect=URLError('timeout')) as fetch:
            with self.assertRaises(RuntimeError):m.install_model(self.root,lambda _:None)
            self.assertEqual(fetch.call_count,len(m.SOURCES))
        self.assertFalse(m.model_ready(self.root/'models'/m.NAME))
        self.assertEqual(list((self.root/'models').iterdir()),[])
    def test_manual_archive(self):
        p=self.root/m.ARCHIVE;p.write_bytes(self.data)
        with patch.object(m,'SHA256',self.digest),patch.object(m.urllib.request,'urlopen') as fetch:
            target=m.install_model(self.root,lambda _:None)
            self.assertTrue(m.model_ready(target));fetch.assert_not_called()
        self.assertEqual(p.read_bytes(),self.data)
    def test_bad_hash(self):
        (self.root/m.ARCHIVE).write_bytes(b'wrong')
        with self.assertRaises(ValueError):m.install_model(self.root,lambda _:None)
    def test_unsafe_zip(self):
        data=fixture(m.NAME+'/../escape.txt')
        (self.root/m.ARCHIVE).write_bytes(data)
        with patch.object(m,'SHA256',hashlib.sha256(data).hexdigest()),self.assertRaises(ValueError):
            m.install_model(self.root,lambda _:None)
        self.assertFalse(m.model_ready(self.root/'models'/m.NAME))
    def test_cancelled(self):
        stop=threading.Event();stop.set()
        with patch.object(m.urllib.request,'urlopen') as fetch,self.assertRaises(InterruptedError):
            m.install_model(self.root,lambda _:None,stop)
        fetch.assert_not_called()
if __name__=='__main__':unittest.main()
