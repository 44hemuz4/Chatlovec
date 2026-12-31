"""Glass pixels, native controls and bounded, event-driven scene cache."""
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch
try:
    from assets.glass import glass_plate, wallpaper, GlassRenderer
    from PIL import ImageFilter
except ImportError:
    GlassRenderer=None

@unittest.skipUnless(GlassRenderer,'Pillow not installed')
class GlassTests(unittest.TestCase):
    def test_plate_is_translucent_in_both_themes(self):
        for theme in ('dark','light'):
            base=wallpaper((520,360),theme)
            scene=base.copy()
            rect=(40,40,480,320)
            glass_plate(scene,base.filter(ImageFilter.GaussianBlur(12)),rect,theme,28)
            self.assertNotEqual(scene.getpixel((90,130)),scene.getpixel((430,130)))
            self.assertNotEqual(scene.getpixel((260,180)),base.getpixel((260,180)))
            self.assertEqual(scene.getpixel((0,0)),base.getpixel((0,0)))

    def test_real_native_window_and_cache(self):
        from app import App
        from core import Message
        try:root=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as tmp, patch('app.SETTINGS',Path(tmp)/'settings.json'), patch('app.model_ready',return_value=True), patch.object(App,'refresh_devices',lambda self:None), patch.object(App,'check_update',lambda self:None):
            Path(tmp,'settings.json').write_text(json.dumps({'hotkey':False}))
            a=App(root)
            try:
                root.update()
                if not root.winfo_viewable() or not a.pages["home"].winfo_ismapped():self.skipTest('No mapped desktop')
                root.update_idletasks()
                def paint():
                    if a.glass.job is not None:root.after_cancel(a.glass.job);a.glass.job=None
                    a.glass.render()
                    root.update_idletasks()
                paint()
                if a.glass.scene_key is None:
                    self.skipTest("Desktop does not expose a mapped glass surface")
                a.state.add(Message('Viewer','Hello glass'))
                a.sync_chat();root.update_idletasks();paint()
                self.assertEqual(a.preview_text.get('1.0','end-1c'),'Hello glass')
                a.show_message_button.invoke()
                self.assertEqual(a.state.payload()['message']['text'],'Hello glass')
                # Text and selected-row geometry may settle over more than one
                # native Configure event. Once stable, no repaint is allowed.
                for _ in range(6):
                    count=a.glass.render_count
                    paint()
                    if a.glass.render_count==count:break
                else:self.fail('Glass scene did not settle')
                self.assertTrue(any(name=='Card.TFrame' for name,_ in a.glass.scene_key[2]))
                paint()
                self.assertEqual(a.glass.render_count,count)
                for key in ('config','test','updates','home'):
                    a.nav_buttons[key].invoke();root.update_idletasks();paint()
                    self.assertEqual(a.active_page,key)
                    self.assertTrue(str(a.nav_buttons[key].cget('style')).endswith('Selected.Nav.TButton'))
                    self.assertGreaterEqual(a.pages[key].winfo_height(),a.pages[key].winfo_reqheight())
                self.assertLessEqual(len(a.glass.cache),4)
            finally:a.close()
        self.assertTrue(a.glass.closed)
        self.assertIsNone(a.glass.job)
