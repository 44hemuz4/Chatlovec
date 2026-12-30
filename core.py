"""ChatLovec: lightweight matching, Twitch read-only client and local overlay."""
import collections
import dataclasses
import difflib
import json
import random
import re
import socket
import ssl
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
BOTS = {'nightbot','streamelements','streamlabs','moobot','fossabot','sery_bot','wizebot'}
WORDS = re.compile(r"[a-zа-я0-9]+", re.I)

def normalize(text):
    return ' '.join(WORDS.findall(text.lower().replace('ё','е')))

@dataclasses.dataclass
class Message:
    user: str
    text: str
    color: str = '#a78bfa'
    badges: str = ''
    id: str = dataclasses.field(default_factory=lambda: uuid.uuid4().hex)
    at: float = dataclasses.field(default_factory=time.monotonic)
    emotes: str = ''
    def public(self):
        return {k:getattr(self,k) for k in ('user','text','color','badges','id','emotes')}

def score(spoken, target):
    a,b = normalize(spoken),normalize(target)
    aw,bw = a.split()[-45:],b.split()
    a=' '.join(aw)
    if len(bw)>35: return 0.0
    if len(aw)<2 or len(bw)<2 or len(b)<10:
        return 0.0
    if len(bw)==2 and len(b)<14:
        return 0.0
    if b in a and (' '+b+' ') in (' '+a+' '):
        return 1.0
    # Compare windows, not a long entire sentence containing streamer's commentary.
    if len(set(aw)&set(bw))/max(len(set(bw)),1)<.34: return 0.0
    best = 0.0
    for length in range(max(2,len(bw)-1), min(len(aw),len(bw)+2)+1):
        for i in range(len(aw)-length+1):
            window=aw[i:i+length]
            overlap=len(set(window)&set(bw))/max(len(set(bw)),1)
            if overlap < .34:
                continue
            ratio=difflib.SequenceMatcher(None,' '.join(window),b,autojunk=False).ratio()
            best=max(best,.65*ratio+.35*overlap)
    return best

class ChatState:
    def __init__(self):
        self.lock=threading.RLock()
        self.messages=collections.deque(maxlen=150)
        self.shown=collections.deque(maxlen=300)
        self.current=None
        self.until=0
        self.last=0
        self.version=0
        self.settings={'duration':7,'threshold':.82,'age':90,'theme':'neon','size':100,'position':'bottom-left','cooldown':4,'emotes':True}
    def configure(self,settings):
        with self.lock:
            self.settings.update(settings)
            self.version+=1
    def add(self,msg):
        if msg.user.lower() not in BOTS and not msg.text.lstrip().startswith(('!','/')) and msg.text.strip():
            with self.lock:
                if not any(x.id==msg.id for x in self.messages):
                    self.messages.append(msg)
    def snapshot(self):
        with self.lock:
            return list(self.messages)
    def clear_chat(self):
        with self.lock:
            self.messages.clear()
            self.shown.clear()
            self.hide()
    def remove(self,mid=None,user=None):
        def match(m):
            return (mid is not None and m.id==mid) or (user is not None and m.user.lower()==user.lower())
        with self.lock:
            self.messages=collections.deque((m for m in self.messages if not match(m)),maxlen=150)
            if self.current and match(self.current):
                self.hide()
    def show(self,msg):
        with self.lock:
            self.current=msg
            self.until=time.monotonic()+float(self.settings['duration'])
            self.last=time.monotonic()
            self.shown.append(msg.id)
            self.version+=1
    def hide(self):
        with self.lock:
            self.current=None
            self.until=0
            self.version+=1
    def match(self,spoken,partial=False):
        spoken=normalize(spoken)
        if len(spoken.split())<2: return None
        # Snapshot before fuzzy comparisons; keeps OBS polling unblocked.
        with self.lock:
            if time.monotonic()-self.last<float(self.settings['cooldown']): return None
            candidates=[m for m in self.messages if time.monotonic()-m.at<=float(self.settings['age']) and m.id not in self.shown]
            threshold=float(self.settings['threshold'])
        ranked=sorted(((score(spoken,m.text),m) for m in candidates),key=lambda p:p[0],reverse=True)
        if not ranked: return None
        confidence,msg=ranked[0]
        if confidence < min(.99,threshold+(.08 if partial else 0)): return None
        if len(ranked)>1 and confidence-ranked[1][0]<.055: return None
        with self.lock:
            if time.monotonic()-self.last<float(self.settings['cooldown']) or msg.id in self.shown or not any(m.id==msg.id for m in self.messages): return None
            self.show(msg)
        return msg,confidence
    def payload(self):
        with self.lock:
            if self.current and time.monotonic()>=self.until:
                self.hide()
            return {'version':self.version,'message':self.current.public() if self.current else None,'settings':dict(self.settings)}

def tags_decode(x):
    return re.sub(r'\\(.)',lambda m:{'s':' ',':':';','r':'\r','n':'\n','\\':'\\'}.get(m[1],m[1]),x)

def parse_irc(line):
    tags={}
    if line.startswith('@'):
        raw,_,line=line.partition(' ')
        tags={k:tags_decode(v) for entry in raw[1:].split(';') if '=' in entry for k,v in [entry.split('=',1)]}
    prefix=''
    if line.startswith(':'):
        prefix,_,line=line[1:].partition(' ')
    head,sep,trail=line.partition(' :')
    parts=head.split()
    return tags,prefix,parts,trail if sep else ''

class TwitchClient(threading.Thread):
    def __init__(self,channel,state,status,login='',token=''):
        super().__init__(daemon=True)
        self.channel=channel
        self.state=state
        self.status=status
        self.login=login or 'justinfan'+str(random.randint(10000,999999))
        self.token=token
        self.stop_event=threading.Event()
        self.sock=None
    def stop(self):
        self.stop_event.set()
        if self.sock:
            try: self.sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
    def send(self,s):
        self.sock.sendall((s+'\r\n').encode())
    def run(self):
        delay=2
        while not self.stop_event.is_set():
            try:
                self.status('chat','Подключение к Twitch…')
                with socket.create_connection(('irc.chat.twitch.tv',6697),timeout=10) as raw:
                    with ssl.create_default_context().wrap_socket(raw,server_hostname='irc.chat.twitch.tv') as sock:
                        self.sock=sock
                        sock.settimeout(1)
                        if self.token:
                            self.send('PASS '+ (self.token if self.token.startswith('oauth:') else 'oauth:'+self.token))
                        self.send('NICK '+self.login)
                        self.send('CAP REQ :twitch.tv/tags twitch.tv/commands')
                        self.send('JOIN #'+self.channel)
                        buffer=b''
                        joined=False
                        started=time.monotonic()
                        while not self.stop_event.is_set():
                            if not joined and time.monotonic()-started>25: raise RuntimeError('Twitch не подтвердил вход в канал')
                            try: data=sock.recv(8192)
                            except socket.timeout: continue
                            if not data: raise OSError('соединение закрыто')
                            buffer+=data
                            if len(buffer)>262144: raise OSError('слишком длинный ответ')
                            while b'\r\n' in buffer:
                                line,buffer=buffer.split(b'\r\n',1)
                                line=line.decode('utf-8','replace')
                                if line.startswith('PING'):
                                    self.send('PONG'+line[4:]); continue
                                tags,prefix,parts,trail=parse_irc(line)
                                if not parts: continue
                                cmd=parts[0]
                                if cmd in ('JOIN','366','ROOMSTATE','PRIVMSG') and not joined:
                                    joined=True; delay=2
                                    self.status('chat','Чат подключён: #'+self.channel)
                                if cmd=='NOTICE' and ('authentication' in trail.lower() or 'login' in trail.lower()):
                                    raise PermissionError('Вход отклонён. Проверьте логин и токен chat:read.')
                                if cmd=='RECONNECT': raise OSError('Twitch запросил переподключение')
                                if cmd=='PRIVMSG':
                                    user=tags.get('display-name') or prefix.split('!')[0]
                                    if not user: continue
                                    color=tags.get('color','')
                                    color=color if re.fullmatch(r'#[0-9a-fA-F]{6}',color) else '#a78bfa'
                                    self.state.add(Message(user,trail,color,tags.get('badges',''),tags.get('id') or uuid.uuid4().hex,emotes=tags.get('emotes','')))
                                elif cmd=='CLEARMSG' and tags.get('target-msg-id'):
                                    self.state.remove(mid=tags['target-msg-id'])
                                elif cmd=='CLEARCHAT':
                                    if trail: self.state.remove(user=trail)
                                    else: self.state.clear_chat()
            except Exception as e:
                if not self.stop_event.is_set(): self.status('chat',f'Чат: {e}. Повтор через {delay} с.')
            finally: self.sock=None
            if self.stop_event.wait(delay): break
            delay=min(delay*2,30)
        self.status('chat','Чат отключён')

class OverlayServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,port,state):
        self.state=state
        super().__init__(('127.0.0.1',port),Handler)
    def start(self):
        threading.Thread(target=self.serve_forever,daemon=True).start()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/state':
            data=json.dumps(self.server.state.payload(),ensure_ascii=False).encode()
            mime='application/json; charset=utf-8'
        elif path in ('/','/overlay','/preview'):
            data=(ROOT/'overlay'/'index.html').read_bytes()
            mime='text/html; charset=utf-8'
        else:
            self.send_error(404); return
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        try: self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError): pass
