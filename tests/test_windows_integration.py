"""Desktop shortcut, icon and hidden entrypoint regressions."""
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from tools import windows_integration as w
from tools import launch

class Integration(unittest.TestCase):
    def fixture(self,base,installed=True):
        root=base/"Папка стримера"; root.mkdir()
        (root/"assets").mkdir()
        (root/"tools").mkdir()
        shutil.copyfile(w.ICON_PATH,root/"assets"/"chatlovec.ico")
        (root/"tools"/"launch.py").touch()
        (root/"START.bat").touch()
        if installed:
            exe=root/".venv"/"Scripts"/"pythonw.exe"
            exe.parent.mkdir(parents=True)
            shutil.copyfile(sys.executable,exe)
        return root.resolve()

    def test_icon_contains_small_and_large_sizes(self):
        raw=w.ICON_PATH.read_bytes()
        reserved,kind,count=struct.unpack_from("<HHH",raw)
        self.assertEqual((reserved,kind),(0,1))
        sizes=[]
        for i in range(count):
            width,height=struct.unpack_from("BB",raw,6+16*i)
            sizes.append((width or 256,height or 256))
        for size in (16,32,48,256): self.assertIn((size,size),sizes)
        self.assertEqual(w.MARK_PATH.read_bytes()[:8],b"\x89PNG\r\n\x1a\n")

    def test_shortcut_uses_existing_venv_launcher_and_icon(self):
        with tempfile.TemporaryDirectory() as d:
            base=pathlib.Path(d); root=self.fixture(base)
            desktop=base/"Рабочий стол"; desktop.mkdir()
            with patch.object(w,"require_windows"),patch.object(w,"desktop_directory",return_value=desktop),patch.object(w,"save_shell_link",side_effect=lambda path,*args:path.touch()) as native:
                link=w.create_desktop_shortcut(root)
                self.assertEqual(w.create_desktop_shortcut(root),link)
            path,exe,args,work,icon=native.call_args.args
            self.assertEqual(path,desktop/"ЧатЛовец.lnk")
            self.assertEqual(exe,root/".venv"/"Scripts"/"pythonw.exe")
            self.assertEqual(args,subprocess.list2cmdline(["-X","utf8",str(root/"tools"/"launch.py")]))
            self.assertEqual(work,root)
            self.assertEqual(icon,root/"assets"/"chatlovec.ico")

    def test_no_venv_uses_setup_launcher(self):
        with tempfile.TemporaryDirectory() as d:
            root=self.fixture(pathlib.Path(d),False)
            self.assertEqual(w.shortcut_target(root),(root/"START.bat",""))

    def test_in_process_launcher_does_not_spawn_on_normal_start(self):
        with patch.object(launch,"dependencies_ready",return_value=True),patch.object(launch.os,"chdir"),patch.object(launch.runpy,"run_path") as run,patch.dict(os.environ,{},clear=False),patch.object(sys,"path",list(sys.path)):
            launch.main()
            run.assert_called_once_with(str(launch.ROOT/"app.py"),run_name="__main__")
            self.assertEqual(os.environ["OMP_NUM_THREADS"],"1")

    def test_setup_fallback_and_no_pillow_requirement(self):
        with patch.object(launch,"dependencies_ready",return_value=False),patch.object(launch.os,"chdir"),patch.object(launch.os,"startfile",create=True) as setup,patch.object(launch.runpy,"run_path") as run,patch.dict(os.environ,{},clear=False):
            launch.main()
            setup.assert_called_once_with(str(launch.ROOT/"START.bat"))
            run.assert_not_called()
        self.assertNotIn("PIL",(w.ROOT/"START.bat").read_text())

    @unittest.skipUnless(sys.platform=="win32","native Windows test")
    def test_native_unicode_shortcut_can_be_recreated_and_read_back(self):
        with tempfile.TemporaryDirectory() as d:
            base=pathlib.Path(d);root=self.fixture(base)
            desktop=base/"Рабочий стол";desktop.mkdir()
            with patch.object(w,"desktop_directory",return_value=desktop):
                path=w.create_desktop_shortcut(root)
                self.assertEqual(w.create_desktop_shortcut(root),path)
            self.assertGreater(path.stat().st_size,76)
            C=w.C; W=w.W
            ole=C.WinDLL("ole32",use_last_error=True)
            init=w.win_function(ole,"CoInitializeEx",C.c_long,C.c_void_p,W.DWORD)
            uninit=w.win_function(ole,"CoUninitialize",None)
            create=w.win_function(ole,"CoCreateInstance",C.c_long,C.POINTER(w.GUID),C.c_void_p,W.DWORD,C.POINTER(w.GUID),C.POINTER(C.c_void_p))
            clsid=w.guid("00021401-0000-0000-C000-000000000046")
            iid=w.guid("000214F9-0000-0000-C000-000000000046")
            iid_file=w.guid("0000010B-0000-0000-C000-000000000046")
            link=C.c_void_p();persist=C.c_void_p()
            w.check_hresult(init(None,2),"test init")
            try:
                w.check_hresult(create(C.byref(clsid),None,1,C.byref(iid),C.byref(link)),"test create")
                w.check_hresult(w.com_method(link,0,C.c_long,C.POINTER(w.GUID),C.POINTER(C.c_void_p))(link,C.byref(iid_file),C.byref(persist)),"test query")
                w.check_hresult(w.com_method(persist,5,C.c_long,W.LPCWSTR,W.DWORD)(persist,str(path),0),"test load")
                buf=C.create_unicode_buffer(32768)
                w.check_hresult(w.com_method(link,3,C.c_long,W.LPWSTR,C.c_int,C.c_void_p,W.DWORD)(link,buf,len(buf),None,0),"test target")
                self.assertTrue(os.path.samefile(os.path.expandvars(buf.value),str(root/".venv"/"Scripts"/"pythonw.exe")),buf.value)
                def read_text(index):
                    buf.value=""
                    w.check_hresult(w.com_method(link,index,C.c_long,W.LPWSTR,C.c_int)(link,buf,len(buf)),"test text")
                    return buf.value
                self.assertEqual(read_text(10),w.shortcut_target(root)[1])
                self.assertTrue(os.path.samefile(read_text(8),str(root)))
                icon_index=C.c_int()
                w.check_hresult(w.com_method(link,16,C.c_long,W.LPWSTR,C.c_int,C.POINTER(C.c_int))(link,buf,len(buf),C.byref(icon_index)),"test icon")
                self.assertEqual(icon_index.value,0)
                self.assertTrue(os.path.samefile(os.path.expandvars(buf.value),str(root/"assets"/"chatlovec.ico")))
            finally:
                if persist.value: w.com_method(persist,2,W.ULONG)(persist)
                if link.value: w.com_method(link,2,W.ULONG)(link)
                uninit()

if __name__=="__main__": unittest.main()
