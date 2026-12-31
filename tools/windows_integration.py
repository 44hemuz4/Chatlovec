"""Native, opt-in Windows desktop integration. No COM subprocess or admin rights."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import subprocess
import sys
import uuid

ROOT=Path(__file__).resolve().parents[1]
APP_ID="4hemuz4.ChatLovec"
ICON_PATH=ROOT/"assets"/"chatlovec.ico"
MARK_PATH=ROOT/"assets"/"chatlovec-mark.png"

def require_windows():
    if sys.platform!="win32":
        raise OSError("Эта функция доступна только в Windows.")

# Native COM interfaces, no scripting host or subprocess required.
class GUID(C.Structure):
    _fields_=[("Data1",C.c_uint32),("Data2",C.c_uint16),("Data3",C.c_uint16),("Data4",C.c_ubyte*8)]


def guid(value):
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


def check_hresult(result,operation):
    code=result & 0xFFFFFFFF
    if code & 0x80000000:
        try: detail=C.FormatError(C.c_int32(code).value).strip()
        except (AttributeError,OSError,ValueError,OverflowError): detail=""
        raise OSError(f"{operation}: HRESULT 0x{code:08X}"+(f" — {detail}" if detail else ""))


def win_function(dll,name,restype,*argtypes):
    fn=getattr(dll,name)
    fn.restype=restype
    fn.argtypes=list(argtypes)
    return fn


def desktop_directory():
    """Resolve the actual per-user Desktop, including redirected OneDrive folders."""
    require_windows()
    shell=C.WinDLL("shell32",use_last_error=True)
    ole=C.WinDLL("ole32",use_last_error=True)
    folder=guid("B4BFCC3A-DB2C-424C-B029-7FE99A87C641")
    out=C.c_void_p()
    find=win_function(shell,"SHGetKnownFolderPath",C.c_long,C.POINTER(GUID),W.DWORD,W.HANDLE,C.POINTER(C.c_void_p))
    free=win_function(ole,"CoTaskMemFree",None,C.c_void_p)
    try:
        check_hresult(find(C.byref(folder),0,None,C.byref(out)),"Не удалось определить рабочий стол")
        if not out.value: raise OSError("Windows не вернула папку рабочего стола.")
        path=Path(C.wstring_at(out.value))
        if not path.is_dir(): raise FileNotFoundError(f"Папка рабочего стола недоступна: {path}")
        return path
    finally:
        if out.value: free(out)


def com_method(interface,index,restype,*argtypes):
    table=C.cast(interface,C.POINTER(C.POINTER(C.c_void_p))).contents
    return C.WINFUNCTYPE(restype,C.c_void_p,*argtypes)(table[index])


def save_shell_link(path,target,arguments,working_directory,icon):
    """Use IShellLinkW and IPersistFile directly rather than cscript/VBScript."""
    ole=C.WinDLL("ole32",use_last_error=True)
    init=win_function(ole,"CoInitializeEx",C.c_long,C.c_void_p,W.DWORD)
    uninit=win_function(ole,"CoUninitialize",None)
    create=win_function(ole,"CoCreateInstance",C.c_long,C.POINTER(GUID),C.c_void_p,W.DWORD,C.POINTER(GUID),C.POINTER(C.c_void_p))
    clsid=guid("00021401-0000-0000-C000-000000000046")
    iid_link=guid("000214F9-0000-0000-C000-000000000046")
    iid_file=guid("0000010B-0000-0000-C000-000000000046")
    link=C.c_void_p(); persist=C.c_void_p()
    check_hresult(init(None,2),"Инициализация COM")
    try:
        check_hresult(create(C.byref(clsid),None,1,C.byref(iid_link),C.byref(link)),"Создание ярлыка Windows")
        def set_text(index,value,label):
            check_hresult(com_method(link,index,C.c_long,W.LPCWSTR)(link,str(value)),label)
        set_text(20,target,"Путь запуска")
        set_text(11,arguments,"Аргументы запуска")
        set_text(9,working_directory,"Рабочая папка")
        set_text(7,"ЧатЛовец — Twitch и OBS","Описание")
        check_hresult(com_method(link,17,C.c_long,W.LPCWSTR,C.c_int)(link,str(icon),0),"Иконка ярлыка")
        query=com_method(link,0,C.c_long,C.POINTER(GUID),C.POINTER(C.c_void_p))
        check_hresult(query(link,C.byref(iid_file),C.byref(persist)),"Подготовка сохранения ярлыка")
        check_hresult(com_method(persist,6,C.c_long,W.LPCWSTR,W.BOOL)(persist,str(path),True),"Сохранение ярлыка")
    finally:
        if persist.value: com_method(persist,2,W.ULONG)(persist)
        if link.value: com_method(link,2,W.ULONG)(link)
        uninit()


def shortcut_target(root):
    """Use pythonw directly in the installed environment, not a permanent launcher."""
    root=Path(root).resolve()
    exe=root/".venv"/"Scripts"/"pythonw.exe"
    launcher=root/"tools"/"launch.py"
    if exe.is_file() and launcher.is_file():
        return exe,subprocess.list2cmdline(["-X","utf8",str(launcher)])
    # Development/manual installations can still access the regular setup.
    return root/"START.bat",""


def create_desktop_shortcut(root=ROOT):
    require_windows()
    root=Path(root).resolve()
    icon=root/"assets"/"chatlovec.ico"
    target,args=shortcut_target(root)
    for required in (root/"START.bat",root/"tools"/"launch.py",icon,target):
        if not required.is_file():
            raise FileNotFoundError(f"Не найден файл: {required}")
    path=desktop_directory()/"ЧатЛовец.lnk"
    save_shell_link(path,target,args,root,icon)
    if not path.is_file():
        raise OSError(f"Windows не сохранила ярлык: {path}")
    return path


def set_app_id():
    if sys.platform=="win32":
        try:
            f=C.windll.shell32.SetCurrentProcessExplicitAppUserModelID
            f.argtypes=[W.LPCWSTR]; f.restype=C.c_long
            f(APP_ID)
        except (OSError,AttributeError):
            pass
