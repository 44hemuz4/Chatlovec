import ctypes
import json
import os
import queue
import re
import shutil
import threading
import time
import tkinter as tk
from tkinter import ttk,messagebox,font as tkfont
import webbrowser
from pathlib import Path
from core import ChatState,Message,TwitchClient,OverlayServer
from speech import Speech
from setup_model import install_model, model_ready, SOURCES, ARCHIVE
import updater
from tools import windows_integration as win
from tools.page_transition import PageTransition
from assets.glass import ThemeAssets, png_image as _png_image, rgb as _rgb, ui_scale

ROOT=Path(__file__).resolve().parent
SETTINGS=ROOT/'settings.json'
DEFAULT={'channel':'','device':'','duration':7,'threshold':82,'age':90,'theme':'neon','size':100,'position':'bottom-left','cooldown':4,'gate':120,'emotes':True,'hotkey':True,'low_priority':True,'ui_theme':'dark'}
# Midnight Glass — two accessible, original glass-inspired palettes.
PALETTES={'dark': {'BG': '#141414',
          'PANEL': '#262626',
          'SIDEBAR': '#202020',
          'FIELD': '#191919',
          'TEXT': '#F5F5F5',
          'MUTED': '#BABABA',
          'ACC': '#2563EB',
          'MINT': '#E5E5E5',
          'SAND': '#D1D1D1',
          'HOVER': '#333333',
          'SELECTED': '#414141',
          'DISABLED': '#888888',
          'DARK_TEXT': '#FFFFFF',
          'DIVIDER': '#3A3A3A',
          'EDGE': '#696969',
          'FOCUS': '#BDBDBD',
          'ACC_HOVER': '#1D4ED8',
          'ACC_DOWN': '#1E40AF'},
 'light': {'BG': '#ECECEC',
           'PANEL': '#F9F9F9',
           'SIDEBAR': '#ECECEC',
           'FIELD': '#EDEDED',
           'TEXT': '#1A1A1A',
           'MUTED': '#585858',
           'ACC': '#2563EB',
           'MINT': '#303030',
           'SAND': '#454545',
           'HOVER': '#E4E4E4',
           'SELECTED': '#D5D5D5',
           'DISABLED': '#858585',
           'DARK_TEXT': '#FFFFFF',
           'DIVIDER': '#D2D2D2',
           'EDGE': '#FFFFFF',
           'FOCUS': '#626262',
           'ACC_HOVER': '#1D4ED8',
           'ACC_DOWN': '#1E40AF'}}
globals().update(PALETTES['dark'])
NAV_ITEMS=(('home','Эфир'),('config','Настройки'),('test','Проверка'),('updates','Обновления'))

def priority():
    if os.name=='nt':
        # BELOW_NORMAL_PRIORITY_CLASS: game and OBS retain scheduling priority.
        from ctypes import wintypes
        kernel=ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype=wintypes.HANDLE
        kernel.SetPriorityClass.argtypes=[wintypes.HANDLE,wintypes.DWORD]
        kernel.SetPriorityClass(kernel.GetCurrentProcess(),0x4000)
        # Keep the native window responsive without raising the priority of
        # Vosk/PortAudio workers or the process as a whole.
        kernel.GetCurrentThread.restype=wintypes.HANDLE
        kernel.SetThreadPriority.argtypes=[wintypes.HANDLE,ctypes.c_int]
        kernel.SetThreadPriority(kernel.GetCurrentThread(),1)

def acquire_instance(path):
    """Hold an OS-owned lock until process exit; a stale file is harmless."""
    handle=Path(path).open('a+b')
    try:
        # Windows allows byte-range locks past EOF; POSIX locks the file.
        handle.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def arm_exit_guard(seconds=6):
    """Last resort: terminate only this process if shutdown ever stalls."""
    def watchdog():
        time.sleep(seconds)
        os._exit(0)
    threading.Thread(target=watchdog,daemon=True,name='ChatLovec-exit-guard').start()


class App:
    def __init__(self,root,exit_guard=None):
        self.root=root;self.exit_guard=exit_guard;self.workers=[]
        self.cfg=DEFAULT.copy()
        try:
            loaded=json.loads(SETTINGS.read_text(encoding='utf-8'))
            self.cfg.update({k:v for k,v in loaded.items() if k in DEFAULT})
        except (OSError,ValueError,TypeError): pass
        self.ui_theme=self.cfg.get('ui_theme','dark')
        if self.ui_theme not in PALETTES: self.ui_theme='dark'
        self.cfg['ui_theme']=self.ui_theme
        globals().update(PALETTES[self.ui_theme])
        self.state=ChatState();self.events=queue.Queue(maxsize=100);self.chat=None;self.speech=None;self.server=None
        self.messages=[];self.last_ids=();self.chat_revision=-1;self.hotkey_stop=threading.Event();self._tick_job=None
        self.device_events=queue.SimpleQueue();self.device_busy=False
        self.shortcut_events=queue.SimpleQueue();self.shortcut_pending=False
        self.model_events=queue.SimpleQueue();self.model_busy=False;self.model_stop=threading.Event()
        self.update_events=queue.SimpleQueue();self.update_stop=threading.Event();self.update_busy=False;self.update_info=None;self.closing=False
        self.version=updater.local_version()
        if self.cfg['low_priority']: priority()
        for port in range(17841,17851):
            try: self.server=OverlayServer(port,self.state);self.server.start();break
            except OSError: continue
        if not self.server: raise RuntimeError('Не удалось запустить локальный оверлей: порты 17841–17850 заняты.')
        self.url=f'http://127.0.0.1:{self.server.server_port}/overlay'
        root.withdraw();root.title(f'ЧатЛовец {self.version}');root.geometry('1120x800');root.minsize(980,740);root.configure(bg=BG)
        # Load the small fixed brand mark once, retaining a Tk reference.
        # Windows uses the multi-resolution .ico for its native window/taskbar.
        self.brand_icon=None
        try:
            self.brand_icon=tk.PhotoImage(master=root,file=str(win.MARK_PATH))
            root.iconphoto(True,self.brand_icon)
        except (OSError,tk.TclError):
            pass
        if os.name=='nt':
            try: root.iconbitmap(default=str(win.ICON_PATH))
            except (OSError,tk.TclError): pass
        self.style()
        self.vars={k:(tk.BooleanVar(value=v) if isinstance(v,bool) else tk.StringVar(value=v)) for k,v in self.cfg.items()}
        self.chat_status=tk.StringVar(value='Чат отключён');self.mic_status=tk.StringVar(value='Микрофон отключён' if model_ready() else 'Включи распознавание, чтобы скачать модель')
        self.heard=tk.StringVar(value='—');self.match_status=tk.StringVar(value='Пока ничего не выведено')
        self.login=tk.StringVar();self.token=tk.StringVar();self.test_text=tk.StringVar(value='Когда уже апнешь титана')
        self.build();self.apply(silent=True)
        # Audio enumeration can load native libraries; only do it when the
        # first window has been painted (or the user clicks refresh).
        self.root.after(250,self.refresh_devices)
        root.deiconify()
        self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.schedule_tick(120)
        self.root.after(4000,self.check_update)
        if os.name=='nt' and self.cfg.get('hotkey'): self.start_worker(self.hotkey,'hotkey')
    def start_worker(self,target,name,daemon=True):
        self.workers=[t for t in self.workers if t.is_alive()]
        thread=threading.Thread(target=target,daemon=daemon,name='ChatLovec-'+name)
        self.workers.append(thread);thread.start()
        return thread

    def style(self):
        s=ttk.Style(self.root)
        s.theme_use('clam')
        s.configure('.',background=BG,foreground=TEXT,font=('Segoe UI',10))
        self._status_font=tkfont.Font(root=self.root,font=('Segoe UI',10))
        self._ui_images=[]
        # DPI-scaled radius; the images are built once and stretched only in
        # their flat centers. Native ttk controls retain keyboard/focus behavior.
        scale=ui_scale(self.root)
        self.theme_assets=ThemeAssets(self.root,PALETTES[self.ui_theme])
        card_r=max(18,round(24*scale)); control_r=max(10,round(14*scale))
        def element(name,color,radius,states=(),matte=BG):
            normal=self.theme_assets.rounded(color,radius,matte=matte,glass=color!=matte);self._ui_images.append(normal)
            variants=[]
            for spec,fill,outline in states:
                img=self.theme_assets.rounded(fill,radius,outline,matte,glass=True);self._ui_images.append(img)
                variants.append((*spec,img))
            s.element_create(name,'image',normal,*variants,border=radius,padding=0,sticky='nsew')
            return name
        s.configure('TFrame',background=BG)
        s.configure('Panel.TFrame',background=PANEL)
        s.configure('Sidebar.TFrame',background=SIDEBAR)
        s.configure('Field.TFrame',background=FIELD)
        for style,bg,radius in (
            ('Card.TFrame',PANEL,card_r),('SideCard.TFrame',SIDEBAR,card_r),
            ('Well.TFrame',FIELD,control_r)):
            name=element(style+'.surface',bg,radius,matte=PANEL if style=='Well.TFrame' else BG)
            s.layout(style,[(name,{'sticky':'nsew'})])
            s.configure(style,background=BG if style!='Well.TFrame' else PANEL)
        for name,bg,fg in (
            ('TLabel',BG,TEXT),('Muted.TLabel',BG,MUTED),
            ('Panel.TLabel',PANEL,TEXT),('PanelMuted.TLabel',PANEL,MUTED),
            ('PanelStatus.TLabel',PANEL,MUTED),('Field.TLabel',FIELD,TEXT),
            ('FieldMuted.TLabel',FIELD,MUTED),('Sidebar.TLabel',SIDEBAR,TEXT),
            ('SidebarMuted.TLabel',SIDEBAR,MUTED)):
            s.configure(name,background=bg,foreground=fg)
        s.configure('PageTitle.TLabel',background=BG,foreground=TEXT,font=('Segoe UI',26))
        s.configure('Section.TLabel',background=PANEL,foreground=TEXT,font=('Segoe UI',14))
        s.configure('Brand.TLabel',background=BG,foreground=TEXT,font=('Segoe UI',15))
        s.configure('Author.TLabel',background=BG,foreground=MUTED,font=('Segoe UI',10))
        s.configure('User.TLabel',background=PANEL,foreground=MINT,font=('Segoe UI',11))
        s.configure('TSeparator',background=DIVIDER)

        def button(style,parent,normal,fg,hover,pressed,padding=(11,8),font=('Segoe UI',10),anchor='center'):
            name=element(style+'.surface',normal,control_r,(
                (('disabled',),FIELD,None),
                (('pressed',),pressed,FOCUS),
                (('focus','active'),hover,FOCUS),
                (('focus',),normal,FOCUS),
                (('active',),hover,None),
            ),matte=parent)
            s.layout(style,[(name,{'sticky':'nsew','children':[
                ('Button.padding',{'sticky':'nsew','children':[('Button.label',{'sticky':'nsew'})]})
            ]})])
            s.configure(style,background=parent,foreground=fg,padding=padding,font=font,anchor=anchor)
            s.map(style,foreground=[('disabled',DISABLED)],background=[('disabled',parent),('active',parent),('pressed',parent),('focus',parent)])
        button('TButton',PANEL,HOVER,TEXT,SELECTED,SELECTED)
        button('Accent.TButton',PANEL,ACC,DARK_TEXT,ACC_HOVER,ACC_DOWN,padding=(12,9),font=('Segoe UI',11))
        button('PageAccent.TButton',BG,ACC,DARK_TEXT,ACC_HOVER,ACC_DOWN,padding=(12,9),font=('Segoe UI',11))
        for style,selected in (('Nav.TButton',False),('Selected.Nav.TButton',True)):
            normal=self.theme_assets.navigation(SIDEBAR,selected)
            hover=self.theme_assets.navigation(HOVER,selected)
            focus=self.theme_assets.navigation(SIDEBAR,selected,True)
            name=style+'.underline'
            s.element_create(name,'image',normal,('focus',focus),('active',hover),border=3,sticky='nsew')
            s.layout(style,[(name,{'sticky':'nsew','children':[('Button.padding',{'sticky':'nsew','children':[('Button.label',{'sticky':'nsew'})]})]})])
            s.configure(style,background=SIDEBAR,foreground=TEXT if selected else MUTED,padding=(15,10),font=('Segoe UI',11))
        button('Theme.TButton',BG,SIDEBAR,TEXT,HOVER,SELECTED,padding=(12,8))

        name=element('Round.Entry.field',FIELD,control_r,(
            (('focus',),FIELD,FOCUS),),matte=PANEL)
        s.layout('TEntry',[(name,{'sticky':'nsew','children':[
            ('Entry.padding',{'sticky':'nsew','children':[('Entry.textarea',{'sticky':'nsew'})]})
        ]})])
        s.configure('TEntry',background=PANEL,fieldbackground=FIELD,foreground=TEXT,
                    insertcolor=TEXT,padding=(10,7),selectbackground=SELECTED,selectforeground=TEXT)
        s.map('TEntry',foreground=[('disabled',DISABLED),('readonly',TEXT)],
              fieldbackground=[('readonly',FIELD),('disabled',FIELD)])
        arrow_size=round(22*scale)
        arrow_color=_rgb(MUTED)
        def arrow_pixel(x,y):
            cx=(arrow_size-1)/2;cy=(arrow_size-1)/2
            # A small solid triangle on transparent background.
            inside=cy-2*scale<=y<=cy+3*scale and abs(x-cx)<=(cy+3*scale-y)
            return (*arrow_color,255 if inside else 0)
        arrow=_png_image(self.root,arrow_size,arrow_size,arrow_pixel)
        self._ui_images.append(arrow)
        s.element_create('Round.Combobox.downarrow','image',arrow,sticky='')
        name=element('Round.Combobox.field',FIELD,control_r,(
            (('focus',),FIELD,FOCUS),),matte=PANEL)
        s.layout('TCombobox',[(name,{'sticky':'nsew','children':[
            ('Round.Combobox.downarrow',{'side':'right','sticky':'ns'}),
            ('Combobox.padding',{'sticky':'nsew','children':[('Combobox.textarea',{'sticky':'nsew'})]})
        ]})])
        s.configure('TCombobox',background=PANEL,fieldbackground=FIELD,foreground=TEXT,
                    padding=(10,7),selectbackground=FIELD,selectforeground=TEXT)
        s.map('TCombobox',fieldbackground=[('readonly',FIELD)],foreground=[('readonly',TEXT)],
              selectbackground=[('readonly',FIELD)],selectforeground=[('readonly',TEXT)])
        check_r=max(3,round(4*scale)); check_size=check_r*2+9
        def checkbox(selected):
            fill=_rgb(TEXT if selected else FIELD);background=_rgb(PANEL);mark=_rgb(BG)
            def distance(x,y,ax,ay,bx,by):
                vx,vy=bx-ax,by-ay
                t=max(0,min(1,((x-ax)*vx+(y-ay)*vy)/(vx*vx+vy*vy)))
                return ((x-ax-t*vx)**2+(y-ay-t*vy)**2)**.5
            def pixel(x,y):
                # Leave a consistent gap between the indicator and its label.
                if x>=check_size: return (0,0,0,0)
                # Small rounded checkbox with a conventional check mark.
                dx=max(check_r-x-.5,0,x+.5-(check_size-check_r))
                dy=max(check_r-y-.5,0,y+.5-(check_size-check_r))
                alpha=max(0,min(1,check_r+.5-(dx*dx+dy*dy)**.5))
                color=tuple(round(c*alpha+b*(1-alpha)) for c,b in zip(fill,background))
                if not selected and alpha>.5 and min(x,y,check_size-x-1,check_size-y-1,check_r-(dx*dx+dy*dy)**.5)<1.2:
                    color=_rgb(FOCUS)
                if selected:
                    q=x/check_size*16;r=y/check_size*16
                    d=min(distance(q,r,4,8,7,11),distance(q,r,7,11,12,5))
                    opacity=max(0,min(1,1.3-d))
                    color=tuple(round(c*opacity+b*(1-opacity)) for c,b in zip(mark,color))
                return (*color,round(255*alpha))
            return _png_image(self.root,check_size+round(6*scale),check_size,pixel)
        checked,unchecked=checkbox(True),checkbox(False)
        self._ui_images.extend((checked,unchecked))
        s.element_create('Round.Checkbutton.indicator','image',unchecked,('selected',checked),sticky='w')
        s.layout('Panel.TCheckbutton',[('Checkbutton.padding',{'sticky':'nsew','children':[
            ('Round.Checkbutton.indicator',{'side':'left','sticky':'w'}),
            ('Checkbutton.focus',{'side':'left','sticky':'w','children':[('Checkbutton.label',{'sticky':'nsew'})]})
        ]})])
        s.configure('Panel.TCheckbutton',background=PANEL,foreground=TEXT,padding=(0,4))
        s.map('Panel.TCheckbutton',background=[('active',PANEL)])
        s.configure('Vertical.TScrollbar',background=HOVER,troughcolor=FIELD,
                    bordercolor=FIELD,arrowcolor=MUTED,lightcolor=HOVER,darkcolor=HOVER,arrowsize=10)
        s.map('Vertical.TScrollbar',background=[('disabled',FIELD),('active',SELECTED)],
              arrowcolor=[('disabled',MUTED)],lightcolor=[('disabled',FIELD)],
              darkcolor=[('disabled',FIELD)],troughcolor=[('disabled',FIELD)])
        s.configure('Preview.Vertical.TScrollbar',background=HOVER,troughcolor=FIELD,bordercolor=FIELD,arrowcolor=MUTED,lightcolor=HOVER,darkcolor=HOVER,arrowsize=10)
        s.map('Preview.Vertical.TScrollbar',background=[('disabled',FIELD)],arrowcolor=[('disabled',FIELD)],lightcolor=[('disabled',FIELD)],darkcolor=[('disabled',FIELD)])
        self.root.option_add('*TCombobox*Listbox.background',FIELD)
        self.root.option_add('*TCombobox*Listbox.foreground',TEXT)
        self.root.option_add('*TCombobox*Listbox.selectBackground',SELECTED)
        self.root.option_add('*TCombobox*Listbox.selectForeground',TEXT)

    def panel(self,parent,padding=19):
        return ttk.Frame(parent,style='Card.TFrame',padding=padding)

    def section(self,parent,text):
        return ttk.Label(parent,text=text,style='Section.TLabel')

    def field(self,parent,row,label,var,values=None,width=12,secret=False,pad_y=4):
        ttk.Label(parent,text=label,style='Panel.TLabel').grid(row=row,column=0,sticky='w',pady=pad_y,padx=(0,10))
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
        w.grid(row=row,column=1,sticky='ew',pady=pad_y)
        return w

    def _short_text(self,value,width):
        # Pixel measurement, not character counts: a live status never pushes
        # other controls out of the window, regardless of font or DPI.
        value=' '.join(value.split())
        if self._status_font.measure(value)<=width: return value
        lo,hi=0,len(value)
        while lo<hi:
            mid=(lo+hi+1)//2
            if self._status_font.measure(value[:mid]+'…')<=width: lo=mid
            else: hi=mid-1
        return value[:lo]+'…'

    def full_text_on_hover(self,label,var,width):
        tip=None;pending=None
        def hide(*_):
            nonlocal tip,pending
            if pending is not None:
                try: self.root.after_cancel(pending)
                except tk.TclError: pass
                pending=None
            if tip is not None:
                old=tip;tip=None
                try: old.destroy()
                except tk.TclError: pass
        def show():
            nonlocal tip,pending
            pending=None
            value=var.get()
            if self._status_font.measure(' '.join(value.split()))<=width: return
            tip=tk.Frame(self.root,bg=DIVIDER)
            content=tk.Label(tip,text=value,bg=FIELD,fg=TEXT,justify='left',
                     wraplength=min(460,self.root.winfo_width()-30),
                     font=('Segoe UI',10),padx=12,pady=8)
            content.pack(padx=1,pady=1)
            # Measure the label itself; no nested GUI event loop on hover.
            w,h=content.winfo_reqwidth()+2,content.winfo_reqheight()+2
            x=label.winfo_rootx()-self.root.winfo_rootx()
            y=label.winfo_rooty()-self.root.winfo_rooty()+label.winfo_height()+5
            x=min(x,self.root.winfo_width()-w-8)
            if y+h>self.root.winfo_height(): y=label.winfo_rooty()-self.root.winfo_rooty()-h-5
            tip.place(x=max(0,x),y=max(0,y),width=w,height=h);tip.lift()
        def hover(*_):
            nonlocal pending
            hide()
            if self._status_font.measure(' '.join(var.get().split()))>width:
                pending=self.root.after(350,show)
        label.bind('<Enter>',hover,add='+')
        label.bind('<Leave>',hide,add='+')
        label.bind('<Unmap>',hide,add='+')
        label.bind('<Destroy>',hide,add='+')
        var.trace_add('write',hide)

    def status_label(self,parent,var,success_prefix,wraplength):
        label=ttk.Label(parent,style='PanelStatus.TLabel')
        width=wraplength-10
        def update(*_):
            value=var.get()
            color=MINT if value.startswith(success_prefix) else SAND if value.startswith(('Ошибка','Не удалось','Чат:')) else MUTED
            label.configure(text=self._short_text(value,width),foreground=color)
        var.trace_add('write',update)
        self.full_text_on_hover(label,var,width)
        update()
        return label

    def _nav_style(self,button,style):
        button.configure(style=style)

    def show_page(self,key):
        previous=getattr(self,'active_page',None)
        if previous==key: return
        self.page_transition.finish()
        # Update the destination before mapping it so the list never appears
        # one row at a time during navigation.
        if key=='home':
            self.sync_chat()
            self.live_label.pack(side='right',anchor='e')
        else: self.live_label.pack_forget()
        if previous is None:
            for frame in self.pages.values(): frame.grid_remove()
        else:
            self.pages[previous].place_forget()
            self._nav_style(self.nav_buttons[previous],'Nav.TButton')
        self.page_title.set(dict(NAV_ITEMS)[key]);self.active_page=key
        self._nav_style(self.nav_buttons[key],'Selected.Nav.TButton')
        self.page_transition.show(self.pages[key],animate=previous is not None)

    def build(self):
        # Reference: flat text navigation, fine underline, open background.
        self.root.columnconfigure(0,weight=1)
        self.root.rowconfigure(1,weight=1)
        header=ttk.Frame(self.root)
        header.grid(row=0,column=0,sticky='ew',padx=34,pady=(22,19))
        nav=ttk.Frame(header)
        nav.pack(side='left')
        self.nav_buttons={}
        for i,(key,label) in enumerate(NAV_ITEMS):
            button=ttk.Button(nav,text=label,style='Nav.TButton',
                              command=lambda key=key:self.show_page(key))
            button.grid(row=0,column=i,sticky='ew',padx=(0,8))
            self.nav_buttons[key]=button
        self.theme_button=ttk.Button(header,text='Светлая тема' if self.ui_theme=='dark' else 'Тёмная тема',
                                     style='Theme.TButton',command=self.change_ui_theme)
        self.theme_button.pack(side='right')
        brand=ttk.Frame(header)
        brand.pack(side='right',padx=18)
        if self.brand_icon is not None:
            ttk.Label(brand,image=self.brand_icon,style='Brand.TLabel').pack(side='left',padx=(0,7))
        ttk.Label(brand,text='ЧатЛовец',style='Brand.TLabel').pack(side='left')

        main=ttk.Frame(self.root)
        main.grid(row=1,column=0,sticky='nsew',padx=34,pady=(0,22))
        self.page_title=tk.StringVar()
        page_header=ttk.Frame(main)
        page_header.pack(fill='x',pady=(0,14))
        ttk.Label(page_header,textvariable=self.page_title,style='PageTitle.TLabel').pack(side='left',anchor='w')
        self.live_label=ttk.Label(page_header,font=('Segoe UI',10,'bold'))
        def update_live(*_):
            status=self.chat_status.get()
            if status.startswith('Чат подключён'):
                label,color='В сети',MINT
            elif status.startswith('Подключение'):
                label,color='Подключение…',SAND
            elif status.startswith('Чат:'):
                label,color='Переподключение',SAND
            else:
                label,color='Не в сети',MUTED
            self.live_label.configure(text=label,foreground=color)
        self.chat_status.trace_add('write',update_live);update_live()

        container=ttk.Frame(main)
        container.pack(fill='both',expand=True)
        container.rowconfigure(0,weight=1);container.columnconfigure(0,weight=1)
        self.pages={}
        self.page_transition=PageTransition(self.root)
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
        self.root.minsize(max(980,self.root.winfo_reqwidth()),max(740,self.root.winfo_reqheight()))
        self.show_page('home')

    def change_ui_theme(self):
        target='light' if self.ui_theme=='dark' else 'dark'
        if not messagebox.askyesno('Оформление',
                'Сохранить новую тему и закрыть ЧатЛовец? Открой приложение снова, чтобы применить её. '
                'Текущие подключения будут остановлены.'):
            return
        self.vars['ui_theme'].set(target)
        if self.apply():
            self.close()
        else:
            self.vars['ui_theme'].set(self.ui_theme)

    def build_home(self,home):
        home.columnconfigure(0,weight=1);home.rowconfigure(0,weight=1)
        # One dominant chat card with a real, selectable message history and
        # a readable preview, rather than a large empty list.
        card=self.panel(home,padding=(26,20))
        card.grid(row=0,column=0,sticky='nsew')
        card.columnconfigure(0,weight=1);card.rowconfigure(1,weight=1)
        head=ttk.Frame(card,style='Panel.TFrame')
        head.grid(row=0,column=0,sticky='ew',pady=(0,8))
        self.section(head,'Twitch-чат').pack(side='left')
        ttk.Button(head,text='Тест',command=self.demo).pack(side='right')
        ttk.Button(head,text='Скрыть',command=self.state.hide).pack(side='right',padx=(0,8))

        content=ttk.Frame(card,style='Panel.TFrame')
        content.grid(row=1,column=0,sticky='nsew')
        content.columnconfigure((0,1),weight=1,uniform='chatcontent')
        content.rowconfigure(0,weight=1)
        history=ttk.Frame(content,style='Panel.TFrame')
        history.grid(row=0,column=0,sticky='nsew',padx=(0,20))
        history.rowconfigure(1,weight=1);history.columnconfigure(0,weight=1)
        ttk.Label(history,text='Последние сообщения',style='PanelMuted.TLabel').grid(row=0,column=0,sticky='w',pady=(0,6))
        well=ttk.Frame(history,style='Well.TFrame',padding=(8,6))
        well.grid(row=1,column=0,sticky='nsew')
        well.columnconfigure(0,weight=1);well.rowconfigure(0,weight=1)
        self.listbox=tk.Listbox(well,bg=FIELD,fg=TEXT,selectbackground=SELECTED,selectforeground=TEXT,
                                 borderwidth=0,highlightthickness=1,highlightbackground=FIELD,highlightcolor=FOCUS,font=('Segoe UI',10),activestyle='none',exportselection=False,width=1,height=5)
        self.listbox.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(well,command=self.listbox.yview)
        scroll.grid(row=0,column=1,sticky='ns')
        self.listbox.configure(yscrollcommand=scroll.set)
        self.no_messages=ttk.Label(well,text='Нет сообщений',style='FieldMuted.TLabel')
        self.no_messages.place(relx=.5,rely=.5,anchor='center')
        self.listbox.bind('<<ListboxSelect>>',self.update_message_preview)
        self.listbox.bind('<Double-Button-1>',lambda e:self.manual())
        self.listbox.bind('<Return>',lambda e:self.manual())

        preview=ttk.Frame(content,style='Panel.TFrame')
        preview.grid(row=0,column=1,sticky='nsew')
        preview.columnconfigure(0,weight=1);preview.rowconfigure(2,weight=1)
        ttk.Label(preview,text='Выбранное сообщение',style='PanelMuted.TLabel').grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,6))
        self.preview_user=tk.StringVar(value='')
        ttk.Label(preview,textvariable=self.preview_user,style='User.TLabel').grid(row=1,column=0,columnspan=2,sticky='w')
        # Allocate the Text in complete font-line increments. The holder
        # consumes available space, but a resize never exposes half a glyph.
        self._preview_font=tkfont.Font(root=self.root,font=('Segoe UI',12))
        line_height=self._preview_font.metrics('linespace')
        holder=ttk.Frame(preview,style='Well.TFrame',height=2*line_height+6)
        holder.grid(row=2,column=0,columnspan=2,sticky='nsew')
        self.preview_text=tk.Text(holder,bg=FIELD,fg=TEXT,wrap='word',relief='flat',bd=0,
                                  highlightthickness=0,padx=8,pady=3,height=2,width=1,
                                  font=self._preview_font,selectbackground=SELECTED,selectforeground=TEXT,takefocus=0)
        preview_scroll=ttk.Scrollbar(holder,command=self.preview_text.yview,style='Preview.Vertical.TScrollbar')
        scroll_width=max(12,preview_scroll.winfo_reqwidth())
        last_layout=None;pending_layout=None;layout_job=None
        def apply_layout():
            nonlocal last_layout,layout_job
            layout_job=None
            width,height=pending_layout
            rows=max(1,(height-16)//line_height)
            height=max(1,min(height,rows*line_height+16))
            rect=(width,height)
            if rect==last_layout: return
            last_layout=rect
            self.preview_text.place(x=5,y=5,width=max(1,width-scroll_width-10),height=max(1,height-10))
            preview_scroll.place(x=max(0,width-scroll_width-5),y=5,width=scroll_width,height=max(1,height-10))
        def resize_preview(event):
            nonlocal pending_layout,layout_job
            pending_layout=(event.width,event.height)
            if layout_job is None: layout_job=self.root.after_idle(apply_layout)
        holder.bind('<Configure>',resize_preview)
        last_range=None
        def preview_scroll_changed(first,last):
            nonlocal last_range
            span=(float(first),float(last))
            if span==last_range: return
            last_range=span
            preview_scroll.set(first,last)
            disabled=span[0]<=0 and span[1]>=1
            if disabled!=preview_scroll.instate(['disabled']):
                preview_scroll.state(['disabled'] if disabled else ['!disabled'])
        self.preview_text.configure(yscrollcommand=preview_scroll_changed)
        self.show_message_button=ttk.Button(preview,text='Показать сообщение',style='Accent.TButton',command=self.manual,state='disabled')
        self.show_message_button.grid(row=3,column=0,columnspan=2,sticky='ew',pady=(12,0))
        self.update_message_preview()
        # A compact result line, next to the action it describes.
        self.match_line=tk.StringVar()
        def sync_match(*_):
            value=self.match_status.get()
            self.match_line.set(self._short_text(value,420))
        self.match_status.trace_add('write',sync_match);sync_match()
        result=ttk.Label(preview,textvariable=self.match_line,style='PanelMuted.TLabel',wraplength=420)
        result.grid(row=4,column=0,columnspan=2,sticky='w',pady=(7,0))
        self.full_text_on_hover(result,self.match_status,420)

        connections=ttk.Frame(home)
        connections.grid(row=1,column=0,sticky='ew',pady=(16,0))
        connections.columnconfigure((0,1),weight=1,uniform='connections')
        chat=self.panel(connections,padding=(26,18))
        chat.grid(row=0,column=0,sticky='nsew',padx=(0,8))
        chat.columnconfigure(1,weight=1)
        self.section(chat,'Подключение Twitch').grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,4))
        self.field(chat,1,'Канал',self.vars['channel'],width=12,pad_y=2)
        self.field(chat,2,'Логин (опц.)',self.login,width=12,pad_y=2)
        self.field(chat,3,'Токен (опц.)',self.token,width=12,secret=True,pad_y=2)
        actions=ttk.Frame(chat,style='Panel.TFrame')
        actions.grid(row=4,column=0,columnspan=2,sticky='ew',pady=(5,6))
        actions.columnconfigure((0,1),weight=1,uniform='chat')
        ttk.Button(actions,text='Подключить',command=self.connect).grid(row=0,column=0,sticky='ew',padx=(0,4))
        ttk.Button(actions,text='Отключить',command=self.disconnect).grid(row=0,column=1,sticky='ew',padx=(4,0))
        self.status_label(chat,self.chat_status,'Чат подключён',300).grid(row=5,column=0,columnspan=2,sticky='w')
        mic=self.panel(connections,padding=(26,18))
        mic.grid(row=0,column=1,sticky='nsew',padx=(8,0))
        self.section(mic,'Микрофон').pack(anchor='w',pady=(0,8))
        device_row=ttk.Frame(mic,style='Panel.TFrame')
        device_row.pack(fill='x',pady=(0,8))
        self.device_box=ttk.Combobox(device_row,textvariable=self.vars['device'],state='readonly',width=12)
        self.device_box.pack(side='left',fill='x',expand=True)
        self.device_refresh=ttk.Button(device_row,text='Обновить',command=self.refresh_devices)
        self.device_refresh.pack(side='left',padx=(6,0))
        mic_actions=ttk.Frame(mic,style='Panel.TFrame')
        mic_actions.pack(fill='x',pady=(0,8))
        ttk.Button(mic_actions,text='Включить распознавание',command=self.start_mic).pack(side='left',fill='x',expand=True)
        ttk.Button(mic_actions,text='Остановить',command=self.stop_mic).pack(side='left',padx=(8,0))
        self.status_label(mic,self.mic_status,'Микрофон активен',300).pack(anchor='w')
        ttk.Label(mic,text='Распознано',style='PanelMuted.TLabel').pack(anchor='w',pady=(9,2))
        self.heard_line=tk.StringVar()
        def sync_heard(*_):
            value=self.heard.get()
            self.heard_line.set(self._short_text(value,290))
        self.heard.trace_add('write',sync_heard);sync_heard()
        heard=ttk.Label(mic,textvariable=self.heard_line,style='Panel.TLabel',wraplength=300)
        heard.pack(anchor='w')
        self.full_text_on_hover(heard,self.heard,290)

        obs=self.panel(home,padding=(21,12))
        obs.grid(row=2,column=0,sticky='ew',pady=(16,0))
        ttk.Label(obs,text='Источник OBS',style='Panel.TLabel').pack(side='left',padx=(0,12))
        path=ttk.Entry(obs,width=18)
        path.insert(0,self.url);path.configure(state='readonly')
        path.pack(side='left',fill='x',expand=True)
        ttk.Button(obs,text='Копировать',command=self.copy).pack(side='left',padx=(8,0))
        ttk.Button(obs,text='Предпросмотр',command=lambda:webbrowser.open(self.url.replace('/overlay','/preview'))).pack(side='left',padx=(8,0))

    def update_message_preview(self,event=None):
        selected=self.listbox.curselection()
        message=self.messages[selected[0]] if selected and selected[0]<len(self.messages) else None
        key=(message.id,message.user,message.text) if message else None
        if getattr(self,'_preview_key',False)==key and bool(self.messages)==getattr(self,'_preview_has_messages',False): return
        self._preview_key=key;self._preview_has_messages=bool(self.messages)
        self.preview_user.set(message.user if message else '')
        self.preview_text.configure(state='normal')
        self.preview_text.delete('1.0','end')
        self.preview_text.insert('1.0',message.text if message else 'Выбери сообщение из чата.')
        self.preview_text.configure(fg=TEXT if message else MUTED,state='disabled')
        self.preview_text.yview_moveto(0)
        self.show_message_button.configure(state='normal' if message else 'disabled')
        if self.messages: self.no_messages.place_forget()
        else: self.no_messages.place(relx=.5,rely=.5,anchor='center')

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
        system.grid(row=1,column=0,columnspan=2,sticky='ew',pady=16)
        self.section(system,'Система').pack(anchor='w',pady=(0,8))
        ttk.Checkbutton(system,text='Горячая клавиша Ctrl+Alt+M',variable=self.vars['hotkey'],style='Panel.TCheckbutton').pack(anchor='w')
        ttk.Checkbutton(system,text='Низкий приоритет Windows',variable=self.vars['low_priority'],style='Panel.TCheckbutton').pack(anchor='w')
        ttk.Label(system,text='Эти две настройки вступят в силу после перезапуска.',style='PanelMuted.TLabel').pack(anchor='w',pady=(6,0))
        shortcut_row=ttk.Frame(system,style='Panel.TFrame')
        shortcut_row.pack(fill='x',pady=(12,0))
        self.shortcut_status=tk.StringVar()
        self.shortcut_button=ttk.Button(shortcut_row,text='Создать ярлык на рабочем столе',
                                        command=self.create_shortcut,state='normal' if os.name=='nt' else 'disabled')
        self.shortcut_button.pack(side='left')
        ttk.Label(shortcut_row,textvariable=self.shortcut_status,style='PanelMuted.TLabel').pack(side='left',padx=12)
        row=ttk.Frame(page)
        row.grid(row=2,column=0,columnspan=2,sticky='ew')
        self.save_status=tk.StringVar()
        ttk.Button(row,text='Сохранить настройки',style='PageAccent.TButton',command=self.save_settings).pack(side='left')
        ttk.Label(row,textvariable=self.save_status,foreground=MINT).pack(side='left',padx=12)

    def create_shortcut(self):
        if self.closing or self.shortcut_pending: return
        self.shortcut_pending=True
        self.shortcut_button.configure(state='disabled')
        self.shortcut_status.set('Создаю ярлык…')
        def work():
            try: self.shortcut_events.put((True,str(win.create_desktop_shortcut(ROOT))))
            except Exception as exc: self.shortcut_events.put((False,str(exc)))
        self.start_worker(work,'desktop-shortcut')

    def poll_shortcut(self):
        try: ok,detail=self.shortcut_events.get_nowait()
        except queue.Empty: return
        self.shortcut_pending=False
        self.shortcut_button.configure(state='normal' if os.name=='nt' else 'disabled')
        self.shortcut_status.set('Ярлык создан или обновлён' if ok else 'Не удалось создать ярлык')
        if not ok and not self.closing:
            messagebox.showerror('Ярлык ЧатЛовца',detail,parent=self.root)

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
        self.update_channel=tk.StringVar(value='Стабильный')
        self.channel_box=ttk.Combobox(panel,textvariable=self.update_channel,values=('Стабильный','Beta (Go)'),state='readonly',width=22)
        self.channel_box.pack(anchor='w',pady=(0,8))
        self.channel_box.bind('<<ComboboxSelected>>',lambda _:self.check_update())
        ttk.Label(panel,text='Beta ставится отдельно; для возврата запусти прежний START.bat.',style='PanelMuted.TLabel',wraplength=560).pack(anchor='w',pady=(0,8))
        ttk.Label(panel,textvariable=self.update_status,style='PanelStatus.TLabel',wraplength=560).pack(anchor='w',pady=(0,12))
        actions=ttk.Frame(panel,style='Panel.TFrame')
        actions.pack(fill='x',pady=(0,16))
        self.check_button=ttk.Button(actions,text='Проверить обновления',command=self.check_update)
        self.check_button.pack(side='left')
        self.install_button=ttk.Button(actions,text='Установить и перезапустить',style='Accent.TButton',command=self.install_update,state='disabled')
        self.install_button.pack(side='left',padx=8)
        ttk.Button(actions,text='GitHub',command=lambda:webbrowser.open('https://github.com/'+updater.REPO+'/releases')).pack(side='right')
        self.section(panel,'Что нового').pack(anchor='w',pady=(0,8))
        notes=ttk.Frame(panel,style='Well.TFrame',padding=8)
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
        self.release_notes.tag_configure('heading',foreground=TEXT,font=('Segoe UI',12,'bold'),spacing1=9,spacing3=5)
        self.release_notes.tag_configure('bullet',lmargin1=0,lmargin2=15,spacing3=4)
        self.release_notes.tag_configure('paragraph',spacing3=3)
        for line in notes[:50000].splitlines():
            if line.startswith('# '): continue
            if line.startswith('## '):
                self.release_notes.insert('end',line[3:]+'\n','heading')
            elif line.startswith('- '):
                self.release_notes.insert('end','• '+line[2:]+'\n','bullet')
            elif line.strip():
                self.release_notes.insert('end',line+'\n','paragraph')
        self.release_notes.configure(state='disabled')
        self.release_notes.yview_moveto(0)
    def update_controls(self):
        self.check_button.configure(state='disabled' if self.update_busy else 'normal')
        self.channel_box.configure(state='disabled' if self.update_busy else 'readonly')
        self.install_button.configure(state='normal' if self.update_info and not self.update_busy else 'disabled')
    def check_update(self):
        if self.update_busy or self.closing: return
        self.update_busy=True;self.update_info=None
        self.update_status.set('Проверяем GitHub…');self.update_controls()
        channel='beta' if self.update_channel.get().startswith('Beta') else 'stable'
        def worker():
            try: self.update_events.put(('checked',updater.check(stop=self.update_stop,channel=channel)))
            except Exception as e: self.update_events.put(('error',str(e)))
        self.start_worker(worker,'update-check')
    def install_update(self):
        if self.update_busy or not self.update_info: return
        message=f'Установить версию {self.update_info[2]}? Чат и OBS временно остановятся.'
        if self.update_info[0]=='beta': message+=' Beta установится в отдельную папку, прежняя версия останется. Whisper и микрофон нужно настроить в Go-версии.'
        if not messagebox.askyesno('Обновление',message): return
        self.update_busy=True;self.update_controls();self.update_status.set('Скачиваем и проверяем файлы…')
        info=self.update_info
        def worker():
            try:
                work=updater.download(info,stop=self.update_stop)
                if self.update_stop.is_set(): shutil.rmtree(work,ignore_errors=True)
                else: self.update_events.put(('ready',work))
            except Exception as e: self.update_events.put(('error',str(e)))
        self.start_worker(worker,'update-download',daemon=False)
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
                else: self.update_status.set('Нет доступных Beta' if self.update_channel.get().startswith('Beta') else 'Установлена актуальная версия')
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
        if self.device_busy or self.closing: return
        self.device_busy=True
        if not self.vars['device'].get(): self.vars['device'].set('По умолчанию')
        self.device_refresh.state(['disabled'])
        def worker():
            try:
                import sounddevice as sd
                values=['По умолчанию']+[f'{i}: {d["name"]}' for i,d in enumerate(sd.query_devices()) if d['max_input_channels']>0]
                self.device_events.put(('ready',values))
            except Exception as e:
                self.device_events.put(('error',str(e)))
        self.start_worker(worker,'devices')

    def poll_devices(self):
        try: kind,value=self.device_events.get_nowait()
        except queue.Empty: return
        self.device_busy=False;self.device_refresh.state(['!disabled'])
        if kind=='ready':
            self.device_box['values']=value
            if self.vars['device'].get() not in value: self.vars['device'].set(value[0])
        else:
            self.mic_status.set('Не удалось получить устройства: '+str(value))

    def apply(self,silent=False):
        try:
            cfg={k:v.get() for k,v in self.vars.items()}
            for k,lo,hi in [('duration',2,30),('threshold',65,97),('age',10,300),('cooldown',1,30),('gate',0,3000),('size',50,150)]:
                cfg[k]=int(cfg[k])
                if not lo<=cfg[k]<=hi: raise ValueError(f'{k}: допустимо {lo}–{hi}')
            self.cfg=cfg
            self.state.configure({**{k:cfg[k] for k in ('duration','age','theme','size','position','cooldown','emotes')},'threshold':cfg['threshold']/100})
            if self.speech: self.speech.gate=cfg['gate']
            # Replace atomically so forced shutdown cannot truncate settings.
            tmp=SETTINGS.with_suffix('.json.tmp')
            try:
                tmp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding='utf-8')
                os.replace(tmp,SETTINGS)
            finally: tmp.unlink(missing_ok=True)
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
            self.start_worker(worker,'model-download',daemon=False)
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
    def sync_chat(self):
        revision,snapshot=self.state.snapshot_since(self.chat_revision)
        if snapshot is None: return False
        self.chat_revision=revision
        items=list(reversed(snapshot))
        ids=tuple(m.id for m in items)
        if ids==self.last_ids: return False
        old_ids=list(self.last_ids);new_set=set(ids)
        selection=self.listbox.curselection()
        old_id=old_ids[selection[0]] if selection and selection[0]<len(old_ids) else None
        top=self.listbox.nearest(0) if old_ids else 0
        at_top=not old_ids or self.listbox.yview()[0]<=0
        # Chat history keeps chronological order. Remove only vanished rows
        # (deletion, expiry, bounded history), then insert only new messages.
        for index in range(len(old_ids)-1,-1,-1):
            if old_ids[index] not in new_set: self.listbox.delete(index)
        existing=[mid for mid in old_ids if mid in new_set]
        old_set=set(existing)
        if existing!=[mid for mid in ids if mid in old_set]:
            # Defensive fallback for a future non-chronological data source.
            self.listbox.delete(0,'end')
            if items: self.listbox.insert('end',*(f'{m.user}: {m.text}' for m in items))
        else:
            index=0
            while index<len(items):
                if ids[index] in old_set:
                    index+=1;continue
                end=index+1
                while end<len(items) and ids[end] not in old_set: end+=1
                self.listbox.insert(index,*(f'{m.user}: {m.text}' for m in items[index:end]))
                index=end
        if at_top:
            self.listbox.yview_moveto(0)
        else:
            anchor=next((x for x in old_ids[top:] if x in new_set),None)
            if anchor is not None: self.listbox.yview(ids.index(anchor))
        desired=(ids.index(old_id),) if old_id in new_set else (0,) if items and not old_ids else ()
        if self.listbox.curselection()!=desired:
            self.listbox.selection_clear(0,'end')
            if desired: self.listbox.selection_set(desired[0])
        self.messages=items;self.last_ids=ids
        self.update_message_preview()
        return True

    def schedule_tick(self,delay):
        if self.closing: return
        if self._tick_job is not None:
            self.root.after_cancel(self._tick_job)
        self._tick_job=self.root.after(delay,self.tick)

    def tick(self):
        # Even a direct tick (e.g. tests) never creates a second polling loop.
        if self._tick_job is not None:
            self.root.after_cancel(self._tick_job);self._tick_job=None
        if self.closing or not self.poll_updates(): return
        self.poll_model();self.poll_devices();self.poll_shortcut()
        self.workers=[t for t in self.workers if t.is_alive()]
        if self.speech and not self.speech.is_alive(): self.speech=None
        if self.chat and not self.chat.is_alive(): self.chat=None
        latest={}
        for _ in range(100):
            try:key,val=self.events.get_nowait()
            except queue.Empty:break
            latest[key]=val
        variables={'chat':self.chat_status,'mic':self.mic_status,'speech':self.heard,'match':self.match_status}
        for key,val in latest.items():
            var=variables.get(key)
            if var is not None and var.get()!=val: var.set(val)
        visible=getattr(self,'active_page',None)=='home' and self.root.state()!='iconic'
        if visible: self.sync_chat()
        active=bool(self.chat and self.chat.is_alive() or self.speech and self.speech.is_alive() or self.model_busy or self.update_busy or self.device_busy or self.shortcut_pending)
        # Handle a burst promptly, otherwise wake less often in idle/minimized mode.
        self.schedule_tick(40 if not self.events.empty() else 120 if visible and active else 250 if active else 500 if visible else 800)

    def close(self):
        if self.closing: return
        self.closing=True
        if self.exit_guard: self.exit_guard()
        # Cancel all producers before doing UI or disk work.
        self.update_stop.set();self.model_stop.set();self.hotkey_stop.set()
        if self.chat: self.chat.stop()
        if self.speech: self.speech.stop()
        self.state.hide()
        deadline=time.monotonic()+4
        try:
            self.page_transition.finish()
            self.root.withdraw()
            for task in self.root.tk.call('after','info'):
                self.root.after_cancel(task)
            self._tick_job=None
            self.apply(silent=True)
        except tk.TclError:
            pass
        finally:
            try: self.root.destroy()
            except tk.TclError: pass
        if self.server:
            self.server.shutdown();self.server.server_close()
        # Wait within a shared budget, not four seconds per worker.
        for worker in [self.chat,self.speech,*self.workers]:
            if worker and worker.is_alive():
                worker.join(max(0,deadline-time.monotonic()))
        # Drain after joining: a download may have completed during close.
        while True:
            try: kind,value=self.update_events.get_nowait()
            except queue.Empty: break
            if kind=='ready': shutil.rmtree(value,ignore_errors=True)


if __name__=='__main__':
    win.set_app_id()
    root=tk.Tk();root.withdraw()
    instance=acquire_instance(ROOT/'.chatlovec.lock')
    if instance is None:
        messagebox.showinfo('ЧатЛовец','ЧатЛовец уже запущен. Закрой предыдущее окно перед повторным запуском.')
        root.destroy()
        raise SystemExit(0)
    # Keep the lock handle alive until the process itself exits, including
    # interpreter shutdown. The OS releases it even after forced termination.
    app=None
    try:
        app=App(root,exit_guard=arm_exit_guard);root.mainloop()
    except Exception as e:
        messagebox.showerror('ЧатЛовец',str(e));raise
    finally:
        if app is not None: app.close()
        else: arm_exit_guard()
