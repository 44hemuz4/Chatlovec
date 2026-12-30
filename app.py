import ctypes
import json
import os
import queue
import re
import shutil
import threading
import tkinter as tk
from tkinter import ttk,messagebox
import webbrowser
from pathlib import Path
from core import ChatState,Message,TwitchClient,OverlayServer
from speech import Speech
from setup_model import install_model, model_ready, SOURCES, ARCHIVE
import updater

ROOT=Path(__file__).resolve().parent
SETTINGS=ROOT/'settings.json'
DEFAULT={'channel':'','device':'','duration':7,'threshold':82,'age':90,'theme':'neon','size':100,'position':'bottom-left','cooldown':4,'gate':120,'emotes':True,'hotkey':True,'low_priority':True}
BG='#10131b'; PANEL='#191e29'; TEXT='#eceef9'; MUTED='#a4adc2'; ACC='#a68aff'

def priority():
    if os.name=='nt':
        # BELOW_NORMAL_PRIORITY_CLASS: game and OBS retain scheduling priority.
        from ctypes import wintypes
        kernel=ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype=wintypes.HANDLE
        kernel.SetPriorityClass.argtypes=[wintypes.HANDLE,wintypes.DWORD]
        kernel.SetPriorityClass(kernel.GetCurrentProcess(),0x4000)

class App:
    def __init__(self,root):
        self.root=root
        self.cfg=DEFAULT.copy()
        try:
            loaded=json.loads(SETTINGS.read_text(encoding='utf-8'))
            self.cfg.update({k:v for k,v in loaded.items() if k in DEFAULT})
        except (OSError,ValueError,TypeError): pass
        self.state=ChatState();self.events=queue.Queue(maxsize=100);self.chat=None;self.speech=None;self.server=None
        self.messages=[];self.last_ids=();self.hotkey_stop=threading.Event()
        self.model_events=queue.SimpleQueue();self.model_busy=False;self.model_stop=threading.Event()
        self.update_events=queue.SimpleQueue();self.update_stop=threading.Event();self.update_busy=False;self.update_info=None;self.closing=False
        self.version=updater.local_version()
        if self.cfg['low_priority']: priority()
        for port in range(17841,17851):
            try: self.server=OverlayServer(port,self.state);self.server.start();break
            except OSError: continue
        if not self.server: raise RuntimeError('Не удалось запустить локальный оверлей: порты 17841–17850 заняты.')
        self.url=f'http://127.0.0.1:{self.server.server_port}/overlay'
        root.title(f'ЧатЛовец {self.version} · by 4hemuz4');root.geometry('1020x790');root.minsize(890,690);root.configure(bg=BG)
        self.style()
        self.vars={k:(tk.BooleanVar(value=v) if isinstance(v,bool) else tk.StringVar(value=v)) for k,v in self.cfg.items()}
        self.chat_status=tk.StringVar(value='Чат отключён');self.mic_status=tk.StringVar(value='Микрофон отключён' if model_ready() else 'Модель не установлена · включи распознавание для загрузки')
        self.heard=tk.StringVar(value='—');self.match_status=tk.StringVar(value='Пока ничего не выведено')
        self.login=tk.StringVar();self.token=tk.StringVar();self.test_text=tk.StringVar(value='Когда уже апнешь титана')
        self.build();self.refresh_devices();self.apply(silent=True)
        self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.root.after(200,self.tick)
        self.root.after(4000,self.check_update)
        if os.name=='nt' and self.cfg.get('hotkey'): threading.Thread(target=self.hotkey,daemon=True).start()
    def style(self):
        s=ttk.Style();s.theme_use('clam')
        s.configure('.',background=BG,foreground=TEXT,font=('Segoe UI',10))
        s.configure('TFrame',background=BG)
        s.configure('Panel.TFrame',background=PANEL)
        s.configure('TLabel',background=BG,foreground=TEXT)
        s.configure('Panel.TLabel',background=PANEL,foreground=TEXT)
        s.configure('Muted.TLabel',background=BG,foreground=MUTED)
        s.configure('TButton',background='#2a3142',foreground=TEXT,borderwidth=0,padding=(11,8))
        s.map('TButton',background=[('active','#404963'),('disabled','#222630')])
        s.configure('Accent.TButton',background='#8b67e8',foreground='#ffffff',font=('Segoe UI',10,'bold'))
        s.map('Accent.TButton',background=[('active','#a58bf2')])
        s.configure('TEntry',fieldbackground='#242a38',foreground=TEXT,insertcolor=TEXT,borderwidth=0,padding=7)
        s.configure('TCombobox',fieldbackground='#242a38',background='#242a38',foreground=TEXT,arrowcolor=TEXT,padding=6)
        s.map('TCombobox',fieldbackground=[('readonly','#242a38')],foreground=[('readonly',TEXT)])
        s.configure('TCheckbutton',background=BG,foreground=TEXT)
        s.configure('TNotebook',background=BG,borderwidth=0)
        s.configure('TNotebook.Tab',background=PANEL,foreground=MUTED,padding=(15,9))
        s.map('TNotebook.Tab',background=[('selected','#343052')],foreground=[('selected',TEXT)])
        self.root.option_add('*TCombobox*Listbox.background',PANEL);self.root.option_add('*TCombobox*Listbox.foreground',TEXT)
    def label(self,parent,text,**kw): return ttk.Label(parent,text=text,**kw)
    def field(self,parent,row,label,var,values=None,width=18):
        self.label(parent,label).grid(row=row,column=0,sticky='w',pady=6,padx=(0,12))
        w=ttk.Combobox(parent,textvariable=var,values=values,state='readonly',width=width) if values else ttk.Entry(parent,textvariable=var,width=width)
        w.grid(row=row,column=1,sticky='ew',pady=6);return w
    def build(self):
        top=ttk.Frame(self.root,padding=(24,18));top.pack(fill='x')
        ttk.Label(top,text='ЧАТЛОВЕЦ',font=('Segoe UI',25,'bold'),foreground=ACC).pack(side='left')
        ttk.Label(top,text='Лёгкий AI-оверлей для Twitch и OBS',style='Muted.TLabel').pack(side='left',padx=18)
        ttk.Button(top,text='Предпросмотр OBS',command=lambda:webbrowser.open(self.url.replace('/overlay','/preview'))).pack(side='right')
        bar=ttk.Frame(self.root,padding=(24,0,24,12));bar.pack(fill='x')
        ttk.Label(bar,text='Источник OBS').pack(side='left',padx=(0,12))
        path=ttk.Entry(bar);path.insert(0,self.url);path.configure(state='readonly');path.pack(side='left',fill='x',expand=True)
        ttk.Button(bar,text='Копировать',command=self.copy).pack(side='left',padx=(8,0))
        tabs=ttk.Notebook(self.root);tabs.pack(fill='both',expand=True,padx=24,pady=(0,12))
        home=ttk.Frame(tabs,padding=14);config=ttk.Frame(tabs,padding=18);test=ttk.Frame(tabs,padding=18)
        tabs.add(home,text='Эфир');tabs.add(config,text='Настройки');tabs.add(test,text='Проверка')
        updates=ttk.Frame(tabs,padding=18);tabs.add(updates,text='Обновления');self.build_updates(updates)
        home.columnconfigure(0,weight=1);home.columnconfigure(1,weight=2);home.rowconfigure(0,weight=1)
        left=ttk.Frame(home);left.grid(row=0,column=0,sticky='nsew',padx=(0,16));left.columnconfigure(1,weight=1)
        ttk.Label(left,text='Подключения',font=('Segoe UI',15,'bold')).grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,8))
        self.field(left,1,'Канал Twitch',self.vars['channel'])
        self.field(left,2,'Логин (опц.)',self.login)
        ttk.Label(left,text='Токен (опц.)').grid(row=3,column=0,sticky='w');ttk.Entry(left,textvariable=self.token,show='•').grid(row=3,column=1,sticky='ew')
        ttk.Button(left,text='Подключить чат',style='Accent.TButton',command=self.connect).grid(row=4,column=0,columnspan=2,sticky='ew',pady=(10,4))
        ttk.Button(left,text='Отключить чат',command=self.disconnect).grid(row=5,column=0,columnspan=2,sticky='ew')
        ttk.Label(left,textvariable=self.chat_status,wraplength=265,foreground=ACC).grid(row=6,column=0,columnspan=2,sticky='w',pady=9)
        ttk.Separator(left).grid(row=7,column=0,columnspan=2,sticky='ew',pady=8)
        ttk.Label(left,text='Микрофон',font=('Segoe UI',15,'bold')).grid(row=8,column=0,columnspan=2,sticky='w')
        self.device_box=ttk.Combobox(left,textvariable=self.vars['device'],state='readonly',width=26);self.device_box.grid(row=9,column=0,columnspan=2,sticky='ew',pady=8)
        ttk.Button(left,text='Обновить устройства',command=self.refresh_devices).grid(row=10,column=0,columnspan=2,sticky='ew')
        ttk.Button(left,text='Включить распознавание',style='Accent.TButton',command=self.start_mic).grid(row=11,column=0,columnspan=2,sticky='ew',pady=(8,4))
        ttk.Button(left,text='Остановить микрофон',command=self.stop_mic).grid(row=12,column=0,columnspan=2,sticky='ew')
        ttk.Label(left,textvariable=self.mic_status,wraplength=265,foreground=ACC).grid(row=13,column=0,columnspan=2,sticky='w',pady=8)
        right=ttk.Frame(home);right.grid(row=0,column=1,sticky='nsew');right.rowconfigure(1,weight=1);right.columnconfigure(0,weight=1)
        ttk.Label(right,text='Последние сообщения',font=('Segoe UI',15,'bold')).grid(row=0,column=0,sticky='w',pady=(0,8))
        frame=ttk.Frame(right);frame.grid(row=1,column=0,sticky='nsew');frame.columnconfigure(0,weight=1);frame.rowconfigure(0,weight=1)
        self.listbox=tk.Listbox(frame,bg=PANEL,fg=TEXT,selectbackground='#56477a',selectforeground='white',borderwidth=0,highlightthickness=0,font=('Segoe UI',11),activestyle='none',exportselection=False)
        self.listbox.grid(row=0,column=0,sticky='nsew');scroll=ttk.Scrollbar(frame,command=self.listbox.yview);scroll.grid(row=0,column=1,sticky='ns');self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.bind('<Double-Button-1>',lambda e:self.manual())
        actions=ttk.Frame(right);actions.grid(row=2,column=0,sticky='ew',pady=8)
        ttk.Button(actions,text='Показать выбранное',style='Accent.TButton',command=self.manual).pack(side='left')
        ttk.Button(actions,text='Скрыть',command=self.state.hide).pack(side='left',padx=7)
        ttk.Button(actions,text='Тест',command=self.demo).pack(side='right')
        ttk.Label(right,text='Распознано:',style='Muted.TLabel').grid(row=3,column=0,sticky='w')
        ttk.Label(right,textvariable=self.heard,wraplength=480).grid(row=4,column=0,sticky='w',pady=(2,7))
        ttk.Label(right,text='Последнее совпадение:',style='Muted.TLabel').grid(row=5,column=0,sticky='w')
        ttk.Label(right,textvariable=self.match_status,wraplength=480,foreground=ACC).grid(row=6,column=0,sticky='w')
        rows=[('Показ, секунд','duration',None),('Точность совпадения, %','threshold',None),('Искать за последние, секунд','age',None),('Пауза между показами, секунд','cooldown',None),('Порог тишины (RMS)','gate',None),('Масштаб, %','size',None),('Стиль','theme',['neon','clean','stream']),('Позиция','position',['bottom-left','bottom-right','top-left','top-right'])]
        config.columnconfigure(1,weight=1)
        for i,(label,key,values) in enumerate(rows): self.field(config,i,label,self.vars[key],values)
        ttk.Checkbutton(config,text='Показывать статичные эмоции Twitch',variable=self.vars['emotes']).grid(row=8,column=0,columnspan=2,sticky='w',pady=5)
        ttk.Checkbutton(config,text='Глобальная клавиша Ctrl+Alt+M (после перезапуска)',variable=self.vars['hotkey']).grid(row=9,column=0,columnspan=2,sticky='w',pady=5)
        ttk.Checkbutton(config,text='Низкий приоритет Windows (после перезапуска)',variable=self.vars['low_priority']).grid(row=10,column=0,columnspan=2,sticky='w',pady=5)
        ttk.Button(config,text='Сохранить настройки',style='Accent.TButton',command=self.apply).grid(row=11,column=0,columnspan=2,sticky='ew',pady=12)
        ttk.Label(config,text='Порог тишины 0 — без отсечения. Если тихая речь теряется, уменьшите до 40–80.',wraplength=720,style='Muted.TLabel').grid(row=12,column=0,columnspan=2,sticky='w')
        ttk.Label(test,text='Проверка без Twitch и микрофона',font=('Segoe UI',16,'bold')).pack(anchor='w',pady=(0,10))
        ttk.Label(test,text='Добавьте пример сообщения, затем введите фразу как будто зачитали её.',wraplength=700).pack(anchor='w')
        ttk.Button(test,text='Добавить тестовое сообщение',command=self.add_demo).pack(anchor='w',pady=12)
        ttk.Entry(test,textvariable=self.test_text).pack(fill='x',pady=5)
        ttk.Button(test,text='Проверить сопоставление',style='Accent.TButton',command=self.test).pack(anchor='w',pady=8)
        ttk.Button(test,text='Показать тестовую карточку сразу',command=self.demo).pack(anchor='w',pady=5)
        ttk.Label(test,textvariable=self.match_status,wraplength=700,foreground=ACC).pack(anchor='w',pady=10)
        ttk.Label(self.root,text='Локально · без платных API · Ctrl+Alt+M — показать последнее сообщение',style='Muted.TLabel').pack(anchor='w',padx=24,pady=(0,12))
    def build_updates(self,tab):
        ttk.Label(tab,text='Обновления ЧатЛовца',font=('Segoe UI',18,'bold')).pack(anchor='w')
        ttk.Label(tab,text='Установлена версия '+self.version,style='Muted.TLabel').pack(anchor='w',pady=(4,16))
        self.update_status=tk.StringVar(value='Проверка при запуске…')
        ttk.Label(tab,textvariable=self.update_status,foreground=ACC,wraplength=730).pack(anchor='w',pady=(0,12))
        actions=ttk.Frame(tab);actions.pack(fill='x',pady=(0,12))
        self.check_button=ttk.Button(actions,text='Проверить обновления',command=self.check_update)
        self.check_button.pack(side='left')
        self.install_button=ttk.Button(actions,text='Установить и перезапустить',style='Accent.TButton',command=self.install_update,state='disabled')
        self.install_button.pack(side='left',padx=8)
        ttk.Button(actions,text='GitHub',command=lambda:webbrowser.open('https://github.com/'+updater.REPO+'/releases')).pack(side='right')
        ttk.Label(tab,text='Что нового',font=('Segoe UI',13,'bold')).pack(anchor='w',pady=(5,6))
        self.release_notes=tk.Text(tab,bg=PANEL,fg=TEXT,insertbackground=TEXT,wrap='word',relief='flat',height=12,font=('Segoe UI',11),padx=12,pady=10)
        self.release_notes.pack(fill='both',expand=True)
        self.set_notes((ROOT/'CHANGELOG.md').read_text(encoding='utf-8'))
        ttk.Label(tab,text='Настройки и скачанная модель сохраняются. Установка только с твоего подтверждения; во время эфира лучше отложить.',style='Muted.TLabel',wraplength=730).pack(anchor='w',pady=(10,0))
    def set_notes(self,notes):
        self.release_notes.configure(state='normal');self.release_notes.delete('1.0','end')
        self.release_notes.insert('1.0',notes[:50000]);self.release_notes.configure(state='disabled')
    def update_controls(self):
        self.check_button.configure(state='disabled' if self.update_busy else 'normal')
        self.install_button.configure(state='normal' if self.update_info and not self.update_busy else 'disabled')
    def check_update(self):
        if self.update_busy or self.closing: return
        self.update_busy=True;self.update_info=None
        self.update_status.set('Проверяем GitHub…');self.update_controls()
        def worker():
            try: self.update_events.put(('checked',updater.check(stop=self.update_stop)))
            except Exception as e: self.update_events.put(('error',str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def install_update(self):
        if self.update_busy or not self.update_info: return
        if not messagebox.askyesno('Обновление',f'Установить версию {self.update_info[2]}? Чат, микрофон и источник OBS ненадолго остановятся. Настройки и модель сохранятся.'): return
        self.update_busy=True;self.update_controls();self.update_status.set('Скачиваем и проверяем файлы…')
        info=self.update_info
        def worker():
            try:
                work=updater.download(info,stop=self.update_stop)
                if self.update_stop.is_set(): shutil.rmtree(work,ignore_errors=True)
                else: self.update_events.put(('ready',work))
            except Exception as e: self.update_events.put(('error',str(e)))
        threading.Thread(target=worker,daemon=False).start()
    def poll_updates(self):
        while True:
            try: kind,value=self.update_events.get_nowait()
            except queue.Empty: break
            self.update_busy=False
            if kind=='checked':
                self.update_info=value
                if value:
                    self.update_status.set('Доступна версия '+value[2]);self.set_notes(value[3] or 'Описание отсутствует.')
                    self.root.title(f'ЧатЛовец {self.version} · доступно {value[2]}')
                else: self.update_status.set('Установлена актуальная версия')
            elif kind=='error':
                self.update_status.set('Ошибка обновления: '+str(value))
            elif kind=='ready':
                try:
                    updater.start_helper(ROOT,value)
                except Exception as e:
                    shutil.rmtree(value,ignore_errors=True);self.update_status.set('Не удалось запустить обновление: '+str(e))
                else:
                    self.close();return False
            self.update_controls()
        return True
    def copy(self):
        self.root.clipboard_clear();self.root.clipboard_append(self.url)
    def refresh_devices(self):
        try:
            import sounddevice as sd
            values=['По умолчанию']+[f'{i}: {d["name"]}' for i,d in enumerate(sd.query_devices()) if d['max_input_channels']>0]
            self.device_box['values']=values
            if self.vars['device'].get() not in values: self.vars['device'].set(values[0])
        except Exception as e: self.mic_status.set('Не удалось получить устройства: '+str(e))
    def apply(self,silent=False):
        try:
            cfg={k:v.get() for k,v in self.vars.items()}
            for k,lo,hi in [('duration',2,30),('threshold',65,97),('age',10,300),('cooldown',1,30),('gate',0,3000),('size',50,150)]:
                cfg[k]=int(cfg[k])
                if not lo<=cfg[k]<=hi: raise ValueError(f'{k}: допустимо {lo}–{hi}')
            self.cfg=cfg
            self.state.configure({**{k:cfg[k] for k in ('duration','age','theme','size','position','cooldown','emotes')},'threshold':cfg['threshold']/100})
            if self.speech: self.speech.gate=cfg['gate']
            SETTINGS.write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding='utf-8')
            if not silent: self.match_status.set('Настройки сохранены')
            return True
        except Exception as e:
            if not silent: messagebox.showerror('Настройки',str(e))
            return False
    def status(self,key,value):
        try: self.events.put_nowait((key,value))
        except queue.Full: pass
    def connect(self):
        ch=self.vars['channel'].get().strip().lower().rstrip('/').split('/')[-1].lstrip('#')
        login=self.login.get().strip().lower();token=self.token.get().strip()
        if not re.fullmatch(r'[a-z0-9_]{1,25}',ch): messagebox.showerror('Twitch','Введите имя канала');return
        if bool(login)!=bool(token) or (login and not re.fullmatch(r'[a-z0-9_]{1,25}',login)) or '\n' in token or '\r' in token: messagebox.showerror('Twitch','Укажите логин и токен chat:read вместе или оставьте оба поля пустыми.');return
        if self.chat and self.chat.is_alive(): messagebox.showinfo('Twitch','Сначала отключите текущий чат и дождитесь завершения.');return
        self.vars['channel'].set(ch)
        if not self.apply(silent=True): return
        self.state.clear_chat();self.chat=TwitchClient(ch,self.state,self.status,login,token);self.chat.start()
    def disconnect(self):
        if self.chat: self.chat.stop()
    def start_mic(self):
        if self.speech and self.speech.is_alive(): return
        if not self.apply(): return
        if self.model_busy: return
        if not model_ready():
            if not messagebox.askyesno('Русская модель Vosk','Скачать компактную модель (около 44 МБ)? Распознавание включится после загрузки. Можно продолжать пользоваться чатом и оверлеем.'): return
            self.model_busy=True;self.model_stop.clear();self.mic_status.set('Подготовка загрузки модели…')
            def worker():
                try:
                    install_model(progress=lambda text:self.model_events.put(('progress',text)),stop=self.model_stop)
                    self.model_events.put(('ready',None))
                except InterruptedError: self.model_events.put(('cancelled',None))
                except Exception as e: self.model_events.put(('error',str(e)))
            threading.Thread(target=worker,daemon=False).start()
            return
        self.launch_mic()
    def launch_mic(self):
        if self.closing or (self.speech and self.speech.is_alive()): return
        d=self.vars['device'].get()
        device=int(d.split(':',1)[0]) if re.match(r'^\d+:',d) else None
        self.speech=Speech(device,self.state,self.status,self.cfg['gate']);self.speech.start()
    def stop_mic(self):
        if self.model_busy:
            self.model_stop.set();self.mic_status.set('Отмена загрузки модели…')
        if self.speech: self.speech.stop()
    def poll_model(self):
        while True:
            try: kind,value=self.model_events.get_nowait()
            except queue.Empty: break
            if kind=='progress':
                if not self.model_stop.is_set(): self.mic_status.set(value)
                continue
            self.model_busy=False
            if kind=='ready':
                if self.model_stop.is_set(): self.mic_status.set('Модель установлена. Распознавание выключено.')
                else: self.launch_mic()
            elif kind=='cancelled': self.mic_status.set('Загрузка отменена. Можно повторить.')
            else:
                self.mic_status.set('Не удалось загрузить модель. Можно повторить.')
                if not self.closing and not self.model_stop.is_set() and messagebox.askyesno('Модель не загрузилась','Скачать ZIP через браузер? Сохраните '+ARCHIVE+' рядом с START.bat, не распаковывая. Если там уже есть повреждённый архив, замените его. Затем снова включите распознавание.\n\n'+str(value)[:900]):
                    webbrowser.open(SOURCES[0][1])

    def manual(self):
        selected=self.listbox.curselection()
        if selected and selected[0]<len(self.messages):
            m=self.messages[selected[0]];self.state.show(m);self.match_status.set('Ручной вывод: '+m.user)
    def add_demo(self):
        for m in self.state.snapshot():
            if m.id.startswith('demo-'): self.state.remove(mid=m.id)
        self.state.add(Message('DotaEnjoyer228','Когда уже апнешь титана','#b79aff','subscriber/3',id='demo-'+str(__import__('time').monotonic())))
        self.match_status.set('Тестовое сообщение добавлено')
    def demo(self):
        self.state.show(Message('DotaEnjoyer228','Брат, а когда ты уже апнешь титана?','#b79aff','subscriber/3'))
    def test(self):
        result=self.state.match(self.test_text.get())
        self.match_status.set(f'Совпадение: {result[0].user} ({result[1]:.0%})' if result else 'Нет уверенного совпадения. Проверьте текст, дубликаты и паузу после показа.')
    def hotkey(self):
        from ctypes import wintypes
        u=ctypes.windll.user32
        if not u.RegisterHotKey(None,1,0x0001|0x0002|0x4000,ord('M')):
            self.status('match','Ctrl+Alt+M занят другим приложением');return
        msg=wintypes.MSG()
        try:
            while not self.hotkey_stop.wait(.1):
                while u.PeekMessageW(ctypes.byref(msg),None,0,0,1):
                    if msg.message==0x0312:
                        items=self.state.snapshot()
                        if items:self.state.show(items[-1])
        finally: u.UnregisterHotKey(None,1)
    def tick(self):
        if not self.poll_updates(): return
        self.poll_model()
        for _ in range(50):
            try:key,val=self.events.get_nowait()
            except queue.Empty:break
            {'chat':self.chat_status,'mic':self.mic_status,'speech':self.heard,'match':self.match_status}[key].set(val)
        items=list(reversed(self.state.snapshot()))
        ids=tuple(m.id for m in items)
        if ids!=self.last_ids:
            selected=self.listbox.curselection()
            old_id=self.messages[selected[0]].id if selected and selected[0]<len(self.messages) else None
            self.listbox.delete(0,'end')
            for m in items: self.listbox.insert('end',f'{m.user}: {m.text}')
            if old_id in ids:self.listbox.selection_set(ids.index(old_id))
            self.messages=items;self.last_ids=ids
        self.root.after(300,self.tick)
    def close(self):
        self.closing=True;self.update_stop.set()
        while True:
            try: kind,value=self.update_events.get_nowait()
            except queue.Empty: break
            if kind=='ready': shutil.rmtree(value,ignore_errors=True)
        self.apply(silent=True);self.disconnect();self.stop_mic();self.hotkey_stop.set();self.root.destroy()
        if self.server: self.server.shutdown();self.server.server_close()

if __name__=='__main__':
    root=tk.Tk()
    try: app=App(root);root.mainloop()
    except Exception as e: messagebox.showerror('ЧатЛовец',str(e));raise
