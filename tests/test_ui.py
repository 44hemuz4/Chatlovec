"""Smoke-test all pages and value mappings when a graphical display is available."""
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from app import App, NAV_ITEMS


class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        def close_window():
            for task in self.root.tk.call('after','info'):
                self.root.after_cancel(task)
            self.root.destroy()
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
            self.assertEqual(self.app.nav_buttons[key].cget('style'), 'Selected.Nav.TButton')
            for other, frame in self.app.pages.items():
                self.assertEqual(frame.winfo_manager() == 'grid', other == key)
            page = self.app.pages[key]
            # Windows hosted runners may not map a top-level window to a visible
            # desktop. The grid manager still verifies navigation; actual pixel
            # geometry is checked whenever the window manager makes it viewable.
            if self.root.winfo_viewable():
                self.assertTrue(page.winfo_ismapped())
                self.assertGreaterEqual(page.winfo_width(), page.winfo_reqwidth())
                self.assertGreaterEqual(page.winfo_height(), page.winfo_reqheight())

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


if __name__ == '__main__':
    unittest.main()
