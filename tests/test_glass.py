"""Regression: resize/chat/tab churn must never allocate new glass textures."""
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch
from assets.glass import MAX_ASSET_EDGE, ThemeAssets

class GlassTests(unittest.TestCase):
    def test_monochrome_palette_except_primary_action(self):
        from app import PALETTES
        for theme,palette in PALETTES.items():
            for role,color in palette.items():
                if role in {"ACC","ACC_HOVER","ACC_DOWN"}:
                    continue
                self.assertEqual(len({color[1:3],color[3:5],color[5:7]}),1,(theme,role,color))

    def test_static_assets_have_no_render_callbacks(self):
        source=Path(__file__).parents[1].joinpath("assets/glass.py").read_text()
        for forbidden in ("ImageFilter","PhotoImage.configure","bind(","after_idle","after("):
            # No callback registration or resizing in the static asset implementation.
            self.assertNotIn(forbidden,source)

    def test_native_navigation_and_messages_do_not_regenerate_textures(self):
        from app import App
        from core import Message
        try:root=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as tmp, patch('app.SETTINGS',Path(tmp)/'settings.json'), patch('app.model_ready',return_value=True), patch.object(App,'refresh_devices',lambda self:None), patch.object(App,'check_update',lambda self:None), patch('app.priority'):
            Path(tmp,'settings.json').write_text(json.dumps({'hotkey':False}))
            a=App(root)
            try:
                root.update_idletasks()
                original=set(root.tk.call("image","names"))
                asset_count=len(a.theme_assets.cache)
                self.assertGreater(asset_count,0)
                for image in list(a.theme_assets.cache.values())+a._ui_images:
                    self.assertLessEqual(max(image.width(),image.height()),MAX_ASSET_EDGE)
                for i in range(18):
                    key=('config','test','updates','home')[i%4]
                    a.nav_buttons[key].invoke()
                    if key=='home':
                        a.state.add(Message('Viewer',f'Message {i}'))
                        a.sync_chat()
                    root.geometry(f'{1120+10*(i%3)}x{800+5*(i%3)}')
                    root.update_idletasks()
                    self.assertEqual(a.active_page,key)
                    self.assertEqual(str(a.nav_buttons[key].cget('style')),'Selected.Nav.TButton')
                a.show_page('home')
                a.state.add(Message('Viewer','Hello glass'))
                a.sync_chat();a.listbox.selection_clear(0,'end');a.listbox.selection_set(0);a.update_message_preview();root.update_idletasks()
                self.assertEqual(a.preview_text.get('1.0','end-1c'),'Hello glass')
                a.show_message_button.invoke()
                self.assertEqual(a.state.payload()['message']['text'],'Hello glass')
                self.assertEqual(len(a.theme_assets.cache),asset_count)
                self.assertEqual(set(root.tk.call("image","names")),original)
            finally:a.close()
        self.assertTrue(a.closing)
        self.assertIsNone(a._tick_job)
