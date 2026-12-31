import sys,time,unittest,json,urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import ChatState, Message, score, parse_irc, OverlayServer
class CoreTests(unittest.TestCase):
    def setUp(self): self.s=ChatState()
    def test_exact_with_commentary(self):
        m=Message('user','Когда уже апнешь титана')
        self.s.add(m)
        self.assertEqual(self.s.match('Брат, когда уже апнешь титана, спрашивает человек')[0],m)
        self.assertIsNone(self.s.match(m.text))
    def test_normalized_message_cache_tracks_text_and_is_not_public(self):
        m=Message('user','Ёжик в тумане')
        self.assertEqual(m.normalized(),'ежик в тумане')
        self.assertIs(m.normalized(),m.normalized())
        m.text='Новое сообщение'
        self.assertEqual(m.normalized(),'новое сообщение')
        self.assertNotIn('_normalized',m.public())

    def test_mismatch_and_short(self):
        self.s.add(Message('user','Когда уже апнешь титана'))
        self.assertIsNone(self.s.match('Я сегодня играю с друзьями'))
        self.assertEqual(score('да','да'),0)
    def test_ambiguity(self):
        for u in ['a','b']: self.s.add(Message(u,'Когда уже апнешь титана'))
        self.assertIsNone(self.s.match('когда уже апнешь титана'))
    def test_old_bot_command(self):
        self.s.add(Message('nightbot','Когда уже апнешь титана'))
        self.s.add(Message('u','!Когда уже апнешь титана'))
        self.s.add(Message('u','Когда уже апнешь титана',at=time.monotonic()-100))
        self.assertEqual(len(self.s.snapshot()),1)
        self.assertIsNone(self.s.match('когда уже апнешь титана'))
    def test_moderation(self):
        m=Message('user','text');self.s.add(m);self.s.show(m);self.s.remove(mid=m.id)
        self.assertIsNone(self.s.payload()['message'])
        self.assertEqual(self.s.snapshot(),[])
    def test_expiry(self):
        self.s.show(Message('u','text'));self.s.until=time.monotonic()-1
        self.assertIsNone(self.s.payload()['message'])
    def test_chat_revision(self):
        rev,items=self.s.snapshot_since(-1)
        self.assertEqual(items,[])
        self.assertEqual(self.s.snapshot_since(rev),(rev,None))
        m=Message('u','text')
        self.s.add(m)
        rev,items=self.s.snapshot_since(rev)
        self.assertEqual(items,[m])
        self.s.remove(mid='unknown')
        self.assertEqual(self.s.snapshot_since(rev),(rev,None))
        self.s.remove(mid=m.id)
        self.assertEqual(self.s.snapshot_since(rev)[1],[])
    def test_wait_payload_wakes_and_expires(self):
        rev=self.s.payload()['version']
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.s.wait_payload,rev,2)
            m=Message('user','text')
            self.s.show(m)
            result=future.result(timeout=1)
            self.assertEqual(result['message']['id'],m.id)
            with self.s.lock:
                self.s.until=time.monotonic()+.06
            result=self.s.wait_payload(result['version'],1)
            self.assertIsNone(result['message'])
            self.assertEqual(self.s.wait_payload(result['version'],.02),result)
    def test_unchanged_settings_do_not_restart_overlay(self):
        d=self.s.payload()
        self.s.configure(d['settings'])
        self.s.hide()
        self.assertEqual(self.s.payload()['version'],d['version'])
    def test_irc(self):
        tags,prefix,parts,trail=parse_irc(r'@display-name=Test\sName;color=#123456;id=abc :test!t@h PRIVMSG #chan :привет : текст')
        self.assertEqual(tags['display-name'],'Test Name')
        self.assertEqual(parts,['PRIVMSG','#chan'])
        self.assertEqual(trail,'привет : текст')
    def test_http(self):
        server=OverlayServer(0,self.s);server.start()
        try:
            url=f'http://127.0.0.1:{server.server_port}'
            self.s.show(Message('u','Привет <script>'))
            with urllib.request.urlopen(url+'/state') as r:
                self.assertEqual(json.load(r)['message']['text'],'Привет <script>')
            with urllib.request.urlopen(url+'/overlay') as r:
                self.assertIn(b'replaceChildren',r.read())
        finally:server.shutdown();server.server_close()
if __name__=='__main__': unittest.main()
