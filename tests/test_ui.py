"""Smoke-test all pages and value mappings when a graphical display is available."""
import tempfile
import threading
import socket
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from app import App, NAV_ITEMS, BG, PANEL
from core import Message


class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        def close_window():
            try:
                for task in self.root.tk.call('after','info'):
                    self.root.after_cancel(task)
                self.root.destroy()
            except tk.TclError: pass
        self.addCleanup(close_window)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = patch('app.SETTINGS', Path(self.temp.name) / 'settings.json')
        self.settings.start()
        self.addCleanup(self.settings.stop)
        self.priority = patch('app.priority')
        self.priority.start()
        self.addCleanup(self.priority.stop)
        self.ready = patch('app.model_ready', return_value=True)
        self.ready.start()
        self.addCleanup(self.ready.stop)
        self.devices = patch.object(App, 'refresh_devices', lambda self: None)
        self.devices.start()
        self.addCleanup(self.devices.stop)
        with patch.dict('app.DEFAULT',{'hotkey':False}), patch.object(App,'check_update',lambda self:None):
            self.app = App(self.root)
        def stop_server():
            self.app.server.shutdown()
            self.app.server.server_close()
            self.app.hotkey_stop.set()
            self.app.update_stop.set()
        self.addCleanup(stop_server)

    def test_sidebar_switches_pages_at_minimum_size(self):
        width,height=self.root.minsize()
        self.root.geometry(f'{width}x{height}')
        self.root.update()
        for key, label in NAV_ITEMS:
            self.app.nav_buttons[key].invoke()
            self.root.update()
            self.assertEqual(self.app.active_page, key)
            self.assertEqual(self.app.page_title.get(), label)
            self.assertTrue(str(self.app.nav_buttons[key].cget('style')).endswith('Selected.Nav.TButton'))
            for other, frame in self.app.pages.items():
                self.assertEqual(frame.winfo_manager() == 'place', other == key)
            page = self.app.pages[key]
            # Windows hosted runners may not map a top-level window to a visible
            # desktop. The grid manager still verifies navigation; actual pixel
            # geometry is checked whenever the window manager makes it viewable.
            if self.root.winfo_viewable():
                self.assertTrue(page.winfo_ismapped())
                self.assertGreaterEqual(page.winfo_width(), page.winfo_reqwidth())
                self.assertGreaterEqual(page.winfo_height(), page.winfo_reqheight())

    def test_brand_and_desktop_shortcut(self):
        import time
        a=self.app
        self.assertIsNotNone(a.brand_icon)
        self.assertEqual(a.brand_icon.width(),32)
        a.show_page('config')
        with patch('app.win.create_desktop_shortcut',return_value=Path('ЧатЛовец.lnk')) as create:
            a.create_shortcut()
            self.assertTrue(a.shortcut_pending)
            self.assertIn('disabled',a.shortcut_button.state())
            a.create_shortcut()
            deadline=time.monotonic()+3
            while a.shortcut_pending and time.monotonic()<deadline:
                a.poll_shortcut();time.sleep(.01)
            self.assertFalse(a.shortcut_pending)
            self.assertEqual(a.shortcut_status.get(),'Ярлык создан или обновлён')
            create.assert_called_once()

    def test_settings_use_stable_internal_values(self):
        self.app.show_page('config')
        frame=self.app.pages['config']
        def walk(w):
            yield w
            for child in w.winfo_children():
                yield from walk(child)
        mapped=[w for w in walk(frame) if hasattr(w,'display_var')]
        self.assertEqual(len(mapped),2)
        self.app.vars['theme'].set('stream')
        self.assertEqual(mapped[0].display_var.get(),'Стрим')
        mapped[0].current(1)
        mapped[0].event_generate('<<ComboboxSelected>>')
        self.assertEqual(self.app.vars['theme'].get(),'clean')
        self.assertTrue(self.app.apply(silent=True))
        self.assertEqual(self.app.cfg['theme'],'clean')


    def test_theme_selection_persists_and_closes(self):
        import json
        import app
        port=self.app.server.server_port
        with patch('app.messagebox.askyesno',return_value=True):
            self.app.theme_button.invoke()
        self.assertTrue(self.app.closing)
        self.assertEqual(json.loads(app.SETTINGS.read_text())['ui_theme'],'light')
        with socket.socket() as sock:
            self.assertNotEqual(sock.connect_ex(('127.0.0.1',port)),0)

    def test_theme_selection_cancel_does_not_close(self):
        with patch('app.messagebox.askyesno',return_value=False):
            self.app.theme_button.invoke()
        self.assertFalse(self.app.closing)
        self.assertEqual(self.app.vars['ui_theme'].get(),'dark')

    def test_chat_preview_and_manual_output(self):
        a=self.app
        self.assertIn('disabled',a.show_message_button.state())
        first=Message('FirstViewer','Привет, стример!')
        a.state.add(first);a.tick()
        self.assertEqual(a.preview_user.get(),first.user)
        self.assertEqual(a.preview_text.get('1.0','end-1c'),first.text)
        self.assertNotIn('disabled',a.show_message_button.state())
        a.show_message_button.invoke()
        self.assertEqual(a.state.payload()['message']['id'],first.id)
        second=Message('SecondViewer','Длинное сообщение ' * 35)
        a.state.add(second);a.tick()
        # A new incoming message must not steal the selected message.
        self.assertEqual(a.preview_user.get(),first.user)
        a.listbox.selection_clear(0,'end');a.listbox.selection_set(0)
        a.update_message_preview()
        self.assertEqual(a.preview_user.get(),second.user)
        self.assertEqual(a.preview_text.get('1.0','end-1c'),second.text)
        a.state.remove(mid=second.id);a.tick()
        self.assertIn('disabled',a.show_message_button.state())
        a.state.clear_chat();a.tick()
        self.assertEqual(a.preview_user.get(),'')
        self.assertIn('disabled',a.show_message_button.state())

    def test_incremental_history_preserves_selection(self):
        a=self.app
        for n in range(40):
            a.state.add(Message('Viewer',f'Message {n}'))
        a.sync_chat();self.root.update()
        a.listbox.selection_clear(0,'end');a.listbox.selection_set(12)
        a.listbox.yview(12)
        selected=a.messages[12].id
        top=a.messages[a.listbox.nearest(0)].id
        with patch.object(a.listbox,'insert',wraps=a.listbox.insert) as insert, patch.object(a.listbox,'delete',wraps=a.listbox.delete) as delete:
            a.state.add(Message('Viewer','New message'))
            a.sync_chat();self.root.update_idletasks()
            self.assertEqual(insert.call_count,1)
            self.assertEqual(delete.call_count,0)
            self.assertEqual(a.messages[a.listbox.curselection()[0]].id,selected)
            if self.root.winfo_viewable() and a.listbox.yview()[0]>0:
                self.assertEqual(a.messages[a.listbox.nearest(0)].id,top)
            a.sync_chat()
            self.assertEqual(insert.call_count,1)
        a.show_page('config')
        a.state.add(Message('Viewer','While hidden'))
        a.tick();self.assertNotEqual(a.messages[0].text,'While hidden')
        a.show_page('home');self.assertEqual(a.messages[0].text,'While hidden')

    def test_close_cancels_workers_and_releases_port(self):
        a=self.app;port=a.server.server_port
        worker=a.start_worker(a.model_stop.wait,'test-model',daemon=False)
        update=a.start_worker(a.update_stop.wait,'test-update',daemon=False)
        a.close()
        self.assertTrue(a.closing)
        self.assertTrue(a.hotkey_stop.is_set())
        self.assertTrue(a.model_stop.is_set())
        self.assertTrue(a.update_stop.is_set())
        self.assertFalse(worker.is_alive())
        self.assertFalse(update.is_alive())
        self.assertIsNone(a._tick_job)
        with socket.socket() as sock:
            self.assertNotEqual(sock.connect_ex(('127.0.0.1',port)),0)
        a.close()  # idempotent

    def test_rounded_theme_assets_and_styles(self):
        from tkinter import ttk
        style=ttk.Style(self.root)
        for name in ('Card.TFrame','SideCard.TFrame','TButton','Accent.TButton','TEntry','TCombobox','Selected.Nav.TButton'):
            self.assertRegex(style.layout(name)[0][0],r'(surface|Round\.|underline)')
        asset=self.app.theme_assets.rounded(PANEL,13,matte=BG)
        self.assertEqual(tuple(asset.get(0,0)),tuple(int(BG[i:i+2],16) for i in (1,3,5)))
        self.assertEqual(tuple(asset.get(15,15)),tuple(int(PANEL[i:i+2],16) for i in (1,3,5)))

    def test_long_status_text_does_not_expand_layout(self):
        a=self.app
        self.root.geometry('%dx%d'%self.root.minsize());self.root.update()
        a.chat_status.set('Чат: Ошибка подключения. ' * 35)
        a.mic_status.set('Не удалось получить устройство. ' * 35)
        a.heard.set('Длинная распознанная фраза. ' * 35)
        a.match_status.set('Длинное совпадение. ' * 35)
        self.root.update()
        self.assertTrue(a.match_line.get().endswith('…'))
        self.assertTrue(a.heard_line.get().endswith('…'))
        self.assertLessEqual(a._status_font.measure(a.match_line.get()),690)
        self.assertLessEqual(a._status_font.measure(a.heard_line.get()),290)
        if self.root.winfo_viewable():
            self.assertGreaterEqual(a.pages['home'].winfo_height(),a.pages['home'].winfo_reqheight())


    def test_live_status_and_release_note_format(self):
        a=self.app
        a.chat_status.set('Чат подключён: #test')
        self.assertEqual(a.live_label.cget('text'),'В сети')
        a.chat_status.set('Чат: Ошибка. Повтор через 5 с.')
        self.assertEqual(a.live_label.cget('text'),'Переподключение')
        a.chat_status.set('Чат отключён')
        self.assertEqual(a.live_label.cget('text'),'Не в сети')
        a.set_notes('# История обновлений\n## Новая версия\n- Пункт')
        self.assertEqual(a.release_notes.get('1.0','end-1c'),'Новая версия\n• Пункт\n')
        self.assertIn('heading',a.release_notes.tag_names('1.0'))


if __name__ == '__main__':
    unittest.main()
