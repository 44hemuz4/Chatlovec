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
# Midnight Ember — общая палитра приложений 4hemuz4.
BG='#151E23'; PANEL='#243237'; SIDEBAR='#1B282D'; FIELD='#18252A'
TEXT='#EFF3F2'; MUTED='#B2C2C5'; ACC='#ED806D'; MINT='#61C3B0'; SAND='#E4BB80'
HOVER='#35484D'; SELECTED='#344B4C'; DISABLED='#617477'; DARK_TEXT='#151E23'
NAV_ITEMS=(('home','Эфир'),('config','Настройки'),('test','Проверка'),('updates','Обновления'))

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
        root.withdraw();root.title(f'ЧатЛовец {self.version}');root.geometry('1120x760');root.minsize(980,710);root.configure(bg=BG)
        self.style()
        self.vars={k:(tk.BooleanVar(value=v) if isinstance(v,bool) else tk.StringVar(value=v)) for k,v in self.cfg.items()}
        self.chat_status=tk.StringVar(value='Чат отключён');self.mic_status=tk.StringVar(value='Микрофон отключён' if model_ready() else 'Включи распознавание, чтобы скачать модель')
        self.heard=tk.StringVar(value='—');self.match_status=tk.StringVar(value='Пока ничего не выведено')
        self.login=tk.StringVar();self.token=tk.StringVar();self.test_text=tk.StringVar(value='Когда уже апнешь титана')
        self.build();self.refresh_devices();self.apply(silent=True);root.deiconify()
        self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.root.after(200,self.tick)
        self.root.after(4000,self.check_update)
        if os.name=='nt' and self.cfg.get('hotkey'): threading.Thread(target=self.hotkey,daemon=True).start()
    def style(self):
        s=ttk.Style(self.root)
        s.theme_use('clam')
        s.configure('.',background=BG,foreground=TEXT,font=('Segoe UI',10))
        s.configure('TFrame',background=BG)
        s.configure('Panel.TFrame',background=PANEL)
        s.configure('Sidebar.TFrame',background=SIDEBAR)
        for name,bg,fg in (
            ('TLabel',BG,TEXT),('Muted.TLabel',BG,MUTED),
            ('Panel.TLabel',PANEL,TEXT),('PanelMuted.TLabel',PANEL,MUTED),
            ('PanelStatus.TLabel',PANEL,MUTED),('Sidebar.TLabel',SIDEBAR,TEXT),
            ('SidebarMuted.TLabel',SIDEBAR,MUTED)):
            s.configure(name,background=bg,foreground=fg)
        s.configure('PageTitle.TLabel',background=BG,foreground=TEXT,font=('Segoe UI',23,'bold'))
        s.configure('Section.TLabel',background=PANEL,foreground=TEXT,font=('Segoe UI',13,'bold'))
        s.configure('Brand.TLabel',background=SIDEBAR,foreground=TEXT,font=('Segoe UI',16,'bold'))
        s.configure('TButton',background=HOVER,foreground=TEXT,borderwidth=0,
                    relief='flat',padding=(10,6),anchor='center',focuscolor=MINT)
        s.map('TButton',background=[('disabled',FIELD),('pressed',SELECTED),('active',SELECTED)],
              foreground=[('disabled',DISABLED)])
        s.configure('Accent.TButton',background=ACC,foreground=DARK_TEXT,font=('Segoe UI',10,'bold'))
        s.map('Accent.TButton',background=[('disabled',FIELD),('pressed','#D86D5C'),('active','#F39886')],
              foreground=[('disabled',DISABLED),('!disabled',DARK_TEXT)])
        for style,bg,fg in (('Nav.TButton',SIDEBAR,MUTED),('Selected.Nav.TButton',SELECTED,MINT)):
            s.configure(style,background=bg,foreground=fg,anchor='w',padding=(12,11),
                        font=('Segoe UI',11),borderwidth=0)
            s.map(style,background=[('pressed',SELECTED),('active',HOVER)],foreground=[('active',TEXT)])
        s.configure('TEntry',fieldbackground=FIELD,foreground=TEXT,insertcolor=TEXT,
                    bordercolor=FIELD,lightcolor=FIELD,darkcolor=FIELD,borderwidth=1,padding=6)
        s.map('TEntry',fieldbackground=[('readonly',FIELD),('disabled',FIELD)],
              bordercolor=[('focus',MINT)],lightcolor=[('focus',MINT)],darkcolor=[('focus',MINT)],
              foreground=[('disabled',DISABLED),('readonly',TEXT)])
        s.configure('TCombobox',fieldbackground=FIELD,background=FIELD,foreground=TEXT,
                    arrowcolor=MUTED,bordercolor=FIELD,lightcolor=FIELD,darkcolor=FIELD,padding=6)
        s.map('TCombobox',fieldbackground=[('readonly',FIELD)],background=[('active',HOVER)],
              foreground=[('readonly',TEXT)],selectbackground=[('readonly',FIELD)],
              selectforeground=[('readonly',TEXT)],bordercolor=[('focus',MINT)])
        s.configure('Panel.TCheckbutton',background=PANEL,foreground=TEXT,indicatorbackground=FIELD,
                    indicatorforeground=DARK_TEXT,padding=(0,4))
        s.map('Panel.TCheckbutton',background=[('active',PANEL)],indicatorbackground=[('selected',MINT)],
              indicatorforeground=[('selected',DARK_TEXT)])
        s.configure('Vertical.TScrollbar',background=HOVER,troughcolor=FIELD,
                    bordercolor=FIELD,arrowcolor=MUTED,lightcolor=HOVER,darkcolor=HOVER,arrowsize=12)
        s.map('Vertical.TScrollbar',background=[('disabled',FIELD),('active',SELECTED)],
              arrowcolor=[('disabled',MUTED)],lightcolor=[('disabled',FIELD)],
              darkcolor=[('disabled',FIELD)],troughcolor=[('disabled',FIELD)])
        self.root.option_add('*TCombobox*Listbox.background',FIELD)
        self.root.option_add('*TCombobox*Listbox.foreground',TEXT)
        self.root.option_add('*TCombobox*Listbox.selectBackground',SELECTED)
        self.root.option_add('*TCombobox*Listbox.selectForeground',TEXT)

    def panel(self,parent,padding=14):
        return ttk.Frame(parent,style='Panel.TFrame',padding=padding)

    def section(self,parent,text):
        return ttk.Label(parent,text=text,style='Section.TLabel')

    def field(self,parent,row,label,var,values=None,width=12,secret=False):
        ttk.Label(parent,text=label,style='Panel.TLabel').grid(row=row,column=0,sticky='w',pady=4,padx=(0,10))
        if isinstance(values,dict):
            display=tk.StringVar(master=parent,value=values.get(var.get(),var.get()))
            w=ttk.Combobox(parent,textvariable=display,values=list(values.values()),state='readonly',width=width)
            w.display_var=display
            reverse={label:key for key,label in values.items()}
            w.bind('<<ComboboxSelected>>',lambda _:var.set(reverse[display.get()]))
            var.trace_add('write',lambda *_:display.set(values.get(var.get(),var.get())))
        elif values:
            w=ttk.Combobox(parent,textvariable=var,values=values,state='readonly',width=width)
        else:
            w=ttk.Entry(parent,textvariable=var,width=width,show='•' if secret else '')
        w.grid(row=row,column=1,sticky='ew',pady=4)
        return w

    def status_label(self,parent,var,success_prefix,wraplength):
        label=ttk.Label(parent,textvariable=var,style='PanelStatus.TLabel',wraplength=wraplength)
        def update(*_):
            value=var.get()
            color=MINT if value.startswith(success_prefix) else SAND if value.startswith(('Ошибка','Не удалось')) else MUTED
            label.configure(foreground=color)
        var.trace_add('write',update)
        update()
        return label

    def show_page(self,key):
        for item,frame in self.pages.items():
            if item!=key: frame.grid_remove()
        page=self.pages[key]
        page.grid()
        self.page_title.set(dict(NAV_ITEMS)[key])
        self.active_page=key
        for item,button in self.nav_buttons.items():
            button.configure(style='Selected.Nav.TButton' if item==key else 'Nav.TButton')

    def build(self):
        self.root.columnconfigure(1,weight=1)
        self.root.rowconfigure(0,weight=1)
        sidebar=ttk.Frame(self.root,style='Sidebar.TFrame',padding=(12,22,12,16))
        sidebar.grid(row=0,column=0,sticky='ns')
        ttk.Label(sidebar,text='ЧатЛовец',style='Brand.TLabel').pack(anchor='w',padx=5)
        ttk.Label(sidebar,text='4hemuz4',style='SidebarMuted.TLabel').pack(anchor='w',padx=5,pady=(2,26))
        self.nav_buttons={}
        for key,label in NAV_ITEMS:
            button=ttk.Button(sidebar,text=label,style='Nav.TButton',width=15,
                              command=lambda key=key:self.show_page(key))
            button.pack(fill='x',pady=3)
            self.nav_buttons[key]=button
        ttk.Label(sidebar,text='v'+self.version,style='SidebarMuted.TLabel').pack(side='bottom',anchor='w',padx=5)

        main=ttk.Frame(self.root,padding=(22,18,22,18))
        main.grid(row=0,column=1,sticky='nsew')
        self.page_title=tk.StringVar()
        ttk.Label(main,textvariable=self.page_title,style='PageTitle.TLabel').pack(anchor='w',pady=(0,16))
        container=ttk.Frame(main)
        container.pack(fill='both',expand=True)
        container.rowconfigure(0,weight=1);container.columnconfigure(0,weight=1)
        self.pages={}
        for key,_ in NAV_ITEMS:
            page=ttk.Frame(container)
            page.grid(row=0,column=0,sticky='nsew')
            self.pages[key]=page
        self.build_home(self.pages['home'])
        self.build_config(self.pages['config'])
        self.build_test(self.pages['test'])
        self.build_updates(self.pages['updates'])
        # Measure all pages before hiding them so Windows DPI/font differences
        # can enlarge the minimum window rather than clip the controls.
        self.root.update_idletasks()
        self.root.minsize(max(980,self.root.winfo_reqwidth()),max(710,self.root.winfo_reqheight()))
        self.show_page('home')

    def build_home(self,home):
        home.columnconfigure(0,weight=1);home.rowconfigure(1,weight=1)
        obs=self.panel(home,padding=(14,10))
        obs.grid(row=0,column=0,sticky='ew',pady=(0,12))
        ttk.Label(obs,text='Источник OBS',style='Panel.TLabel').pack(side='left',padx=(0,12))
        path=ttk.Entry(obs,width=18)
        path.insert(0,self.url);path.configure(state='readonly')
        path.pack(side='left',fill='x',expand=True)
        ttk.Button(obs,text='Копировать',command=self.copy).pack(side='left',padx=(8,0))
        ttk.Button(obs,text='Предпросмотр',command=lambda:webbrowser.open(self.url.replace('/overlay','/preview'))).pack(side='left',padx=(8,0))

        body=ttk.Frame(home)
        body.grid(row=1,column=0,sticky='nsew')
        body.columnconfigure(1,weight=1);body.rowconfigure(0,weight=1)
        left=ttk.Frame(body)
        left.grid(row=0,column=0,sticky='ns',padx=(0,12))
        chat=self.panel(left)
        chat.pack(fill='x',pady=(0,12))
        chat.columnconfigure(1,weight=1)
        self.section(chat,'Twitch-чат').grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,6))
        self.field(chat,1,'Канал',self.vars['channel'],width=15)
        self.field(chat,2,'Логин (опц.)',self.login,width=15)
        self.field(chat,3,'Токен (опц.)',self.token,width=15,secret=True)
        actions=ttk.Frame(chat,style='Panel.TFrame')
        actions.grid(row=4,column=0,columnspan=2,sticky='ew',pady=(8,6))
        actions.columnconfigure((0,1),weight=1,uniform='chat')
        ttk.Button(actions,text='Подключить',command=self.connect).grid(row=0,column=0,sticky='ew',padx=(0,4))
        ttk.Button(actions,text='Отключить',command=self.disconnect).grid(row=0,column=1,sticky='ew',padx=(4,0))
        self.status_label(chat,self.chat_status,'Чат подключён',230).grid(row=5,column=0,columnspan=2,sticky='w')
        mic=self.panel(left)
        mic.pack(fill='x')
        self.section(mic,'Микрофон').pack(anchor='w',pady=(0,8))
        device_row=ttk.Frame(mic,style='Panel.TFrame')
        device_row.pack(fill='x',pady=(0,8))
        self.device_box=ttk.Combobox(device_row,textvariable=self.vars['device'],state='readonly',width=15)
        self.device_box.pack(side='left',fill='x',expand=True)
        ttk.Button(device_row,text='Обновить',command=self.refresh_devices).pack(side='left',padx=(6,0))
        ttk.Button(mic,text='Включить распознавание',command=self.start_mic).pack(fill='x')
        ttk.Button(mic,text='Остановить микрофон',command=self.stop_mic).pack(fill='x',pady=(6,8))
        self.status_label(mic,self.mic_status,'Микрофон активен',230).pack(anchor='w')

        right=self.panel(body)
        right.grid(row=0,column=1,sticky='nsew')
        right.columnconfigure(0,weight=1);right.rowconfigure(1,weight=1)
        self.section(right,'Последние сообщения').grid(row=0,column=0,sticky='w',pady=(0,10))
        frame=ttk.Frame(right,style='Panel.TFrame')
        frame.grid(row=1,column=0,sticky='nsew')
        frame.columnconfigure(0,weight=1);frame.rowconfigure(0,weight=1)
        self.listbox=tk.Listbox(frame,bg=FIELD,fg=TEXT,selectbackground=SELECTED,selectforeground=TEXT,
                                 borderwidth=0,highlightthickness=1,highlightbackground=FIELD,
                                 highlightcolor=MINT,font=('Segoe UI',11),activestyle='none',exportselection=False,width=1,height=5)
        self.listbox.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(frame,command=self.listbox.yview)
        scroll.grid(row=0,column=1,sticky='ns')
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.bind('<Double-Button-1>',lambda e:self.manual())
        self.listbox.bind('<Return>',lambda e:self.manual())
        actions=ttk.Frame(right,style='Panel.TFrame')
        actions.grid(row=2,column=0,sticky='ew',pady=10)
        ttk.Button(actions,text='Показать выбранное',style='Accent.TButton',command=self.manual).pack(side='left')
        ttk.Button(actions,text='Скрыть',command=self.state.hide).pack(side='left',padx=6)
        ttk.Button(actions,text='Тест',command=self.demo).pack(side='right')
        ttk.Label(right,text='Распознано',style='PanelMuted.TLabel').grid(row=3,column=0,sticky='w')
        ttk.Label(right,textvariable=self.heard,style='Panel.TLabel',wraplength=330).grid(row=4,column=0,sticky='w',pady=(2,8))
        ttk.Label(right,text='Последнее совпадение',style='PanelMuted.TLabel').grid(row=5,column=0,sticky='w')
        ttk.Label(right,textvariable=self.match_status,style='PanelStatus.TLabel',wraplength=330).grid(row=6,column=0,sticky='w')

    def build_config(self,page):
        page.columnconfigure((0,1),weight=1,uniform='settings')
        speech=self.panel(page)
        speech.grid(row=0,column=0,sticky='nsew',padx=(0,6))
        speech.columnconfigure(1,weight=1)
        self.section(speech,'Распознавание').grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,10))
        for i,(label,key) in enumerate((
            ('Точность, %','threshold'),('История, сек.','age'),
            ('Пауза, сек.','cooldown'),('Порог тишины','gate')),1):
            self.field(speech,i,label,self.vars[key],width=8)
        ttk.Label(speech,text='Порог 0 отключает отсечение тишины. При тихой речи попробуй 40–80.',
                  style='PanelMuted.TLabel',wraplength=260).grid(row=5,column=0,columnspan=2,sticky='w',pady=(8,0))
        overlay=self.panel(page)
        overlay.grid(row=0,column=1,sticky='nsew',padx=(6,0))
        overlay.columnconfigure(1,weight=1)
        self.section(overlay,'OBS-оверлей').grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,10))
        for i,(label,key,values) in enumerate((
            ('Показ, сек.','duration',None),('Масштаб, %','size',None),
            ('Стиль','theme',{'neon':'Неон','clean':'Минимализм','stream':'Стрим'}),
            ('Позиция','position',{'bottom-left':'Слева внизу','bottom-right':'Справа внизу',
                                  'top-left':'Слева вверху','top-right':'Справа вверху'})),1):
            self.field(overlay,i,label,self.vars[key],values,width=12)
        ttk.Checkbutton(overlay,text='Статичные эмоции Twitch',variable=self.vars['emotes'],
                        style='Panel.TCheckbutton').grid(row=5,column=0,columnspan=2,sticky='w',pady=8)
        system=self.panel(page)
        system.grid(row=1,column=0,columnspan=2,sticky='ew',pady=12)
        self.section(system,'Система').pack(anchor='w',pady=(0,8))
        ttk.Checkbutton(system,text='Горячая клавиша Ctrl+Alt+M',variable=self.vars['hotkey'],style='Panel.TCheckbutton').pack(anchor='w')
        ttk.Checkbutton(system,text='Низкий приоритет Windows',variable=self.vars['low_priority'],style='Panel.TCheckbutton').pack(anchor='w')
        ttk.Label(system,text='Эти две настройки вступят в силу после перезапуска.',style='PanelMuted.TLabel').pack(anchor='w',pady=(6,0))
        row=ttk.Frame(page)
        row.grid(row=2,column=0,columnspan=2,sticky='ew')
        self.save_status=tk.StringVar()
        ttk.Button(row,text='Сохранить настройки',style='Accent.TButton',command=self.save_settings).pack(side='left')
        ttk.Label(row,textvariable=self.save_status,foreground=MINT).pack(side='left',padx=12)

    def save_settings(self):
        self.save_status.set('Настройки сохранены' if self.apply() else '')

    def build_test(self,page):
        panel=self.panel(page,padding=18)
        panel.pack(fill='x')
        self.section(panel,'Сопоставление без эфира').pack(anchor='w',pady=(0,10))
        ttk.Button(panel,text='Добавить тестовое сообщение',command=self.add_demo).pack(anchor='w',pady=(0,12))
        ttk.Label(panel,text='Фраза для распознавания',style='Panel.TLabel').pack(anchor='w')
        ttk.Entry(panel,textvariable=self.test_text).pack(fill='x',pady=(5,12))
        ttk.Button(panel,text='Проверить сопоставление',style='Accent.TButton',command=self.test).pack(anchor='w')
        ttk.Label(panel,textvariable=self.match_status,style='PanelStatus.TLabel',wraplength=570).pack(anchor='w',pady=(12,0))
        preview=self.panel(page,padding=18)
        preview.pack(fill='x',pady=12)
        self.section(preview,'Предпросмотр карточки').pack(anchor='w',pady=(0,10))
        ttk.Button(preview,text='Показать тестовую карточку',command=self.demo).pack(side='left')
        ttk.Button(preview,text='Открыть предпросмотр',command=lambda:webbrowser.open(self.url.replace('/overlay','/preview'))).pack(side='left',padx=8)

    def build_updates(self,tab):
        panel=self.panel(tab)
        panel.pack(fill='both',expand=True)
        self.section(panel,'Установлена версия '+self.version).pack(anchor='w',pady=(0,10))
        self.update_status=tk.StringVar(value='Проверка при запуске…')
        ttk.Label(panel,textvariable=self.update_status,style='PanelStatus.TLabel',wraplength=560).pack(anchor='w',pady=(0,12))
        actions=ttk.Frame(panel,style='Panel.TFrame')
        actions.pack(fill='x',pady=(0,16))
        self.check_button=ttk.Button(actions,text='Проверить обновления',command=self.check_update)
        self.check_button.pack(side='left')
        self.install_button=ttk.Button(actions,text='Установить и перезапустить',style='Accent.TButton',command=self.install_update,state='disabled')
        self.install_button.pack(side='left',padx=8)
        ttk.Button(actions,text='GitHub',command=lambda:webbrowser.open('https://github.com/'+updater.REPO+'/releases')).pack(side='right')
        self.section(panel,'Что нового').pack(anchor='w',pady=(0,8))
        notes=ttk.Frame(panel,style='Panel.TFrame')
        notes.pack(fill='both',expand=True)
        self.release_notes=tk.Text(notes,bg=FIELD,fg=TEXT,insertbackground=TEXT,wrap='word',relief='flat',
                                   height=8,width=1,font=('Segoe UI',11),padx=12,pady=10,highlightthickness=0)
        self.release_notes.pack(side='left',fill='both',expand=True)
        scrollbar=ttk.Scrollbar(notes,command=self.release_notes.yview)
        scrollbar.pack(side='right',fill='y');self.release_notes.configure(yscrollcommand=scrollbar.set)
        self.set_notes((ROOT/'CHANGELOG.md').read_text(encoding='utf-8'))
        ttk.Label(panel,text='Обновляйся между эфирами: источник OBS временно отключится.',
                  style='PanelMuted.TLabel',wraplength=560).pack(anchor='w',pady=(10,0))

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
                    self.root.title(f'ЧатЛовец {self.version} — доступно {value[2]}')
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
            if not silent and hasattr(self,'save_status'): self.save_status.set('Настройки сохранены')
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
