"""เทสต์การซ่อนราคาเอง (ไม่เปิดหน้าต่างจริง — ใช้นาฬิกาจำลองแทน Tk)."""

import json
import os
import tempfile
import unittest

from poe_price.app import App
from poe_price.capture import Monitor
from poe_price.config import AppConfig
from poe_price.icon_scan import IconRow
from poe_price.models import PriceEntry


class FakeRoot:
    def __init__(self):
        self.now, self.jobs, self._next = 0, {}, 0

    def after(self, ms, fn):
        self._next += 1
        self.jobs[self._next] = (self.now + ms, fn)
        return self._next

    def after_cancel(self, job):
        self.jobs.pop(job, None)

    def advance(self, seconds):
        self.now += round(seconds * 1000)
        for job, (due, fn) in sorted(self.jobs.items()):
            if due <= self.now and job in self.jobs:
                del self.jobs[job]
                fn()


class FakeOverlay:
    def __init__(self):
        self.root, self.items, self.monitor = FakeRoot(), [], Monitor(0, 0, 1920, 1080)

    def render(self, items):
        self.items = items

    def clear(self):
        self.items = []

    def px(self, n):
        return n


class Quote:
    title, note, trade = "Divine Orb", None, False

    def total(self, unit):
        return 1.0


def make_app(auto_hide):
    app = App.__new__(App)  # ข้าม __init__ (เปิด Tk + repository จริง)
    app.config = AppConfig(auto_hide=auto_hide)
    app.config.save = lambda *a: None
    app.overlay = FakeOverlay()
    app._status = lambda text: None
    app._popup = app._icon_rows = app._last_rows = app._hide_timer = None
    app._showing = app._busy = False
    return app


ROWS = [IconRow(100, 100, 52, 52, ("divine orb",), (PriceEntry(1, 300, 30),), 0.95)]


class AutoHideTests(unittest.TestCase):
    def test_icon_prices_disappear_after_set_time(self):
        app = make_app(30)
        app._show_icons(1, ROWS)
        app.overlay.root.advance(29)
        self.assertTrue(app.overlay.items)
        app.overlay.root.advance(1)
        self.assertEqual((app.overlay.items, app._showing, app._icon_rows), ([], False, None))

    def test_zero_keeps_prices_until_key_pressed(self):
        app = make_app(0)
        app._show_icons(1, ROWS)
        app.overlay.root.advance(3600)
        self.assertTrue(app.overlay.items)
        app._toggle_icons()
        self.assertEqual(app.overlay.items, [])

    def test_changing_currency_restarts_countdown(self):
        app = make_app(10)
        app._show_icons(1, ROWS)
        app.overlay.root.advance(9)
        app._cycle_currency()
        app.overlay.root.advance(9)
        self.assertTrue(app.overlay.items)
        app.overlay.root.advance(1)
        self.assertEqual(app.overlay.items, [])

    def test_manual_hide_cancels_timer(self):
        app = make_app(10)
        app._show_icons(1, ROWS)
        app._toggle()
        self.assertEqual(app.overlay.root.jobs, {})

    def test_text_scan_prices_disappear(self):
        app = make_app(10)
        app._last_rows, app._showing = [], True
        app._render_rows()
        app.overlay.root.advance(10)
        self.assertFalse(app._showing)

    def test_popup_timer_does_not_remove_icon_prices(self):
        # กด Ctrl+C ระหว่างรอผล F7: ตัวจับเวลา 15 วิของป้ายเดิมต้องไม่ลบราคาในช่อง
        app = make_app(30)
        app._popup = {"quote": Quote(), "trade": None, "pos": (5, 5)}
        app._render_popup()
        app._show_icons(1, ROWS)
        self.assertIsNone(app._popup)
        app.overlay.root.advance(16)
        self.assertTrue(app.overlay.items)

    def test_popup_always_hides_even_when_auto_hide_off(self):
        app = make_app(0)
        app._popup = {"quote": Quote(), "trade": None, "pos": (5, 5)}
        app._render_popup()
        app.overlay.root.advance(15)
        self.assertEqual(app.overlay.items, [])


class AutoHideConfigTests(unittest.TestCase):
    def load(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            return AppConfig.load(path)

    def test_old_config_gets_default(self):
        self.assertEqual(self.load({"currency": "divine"}).auto_hide, 30)

    def test_saved_value_is_kept(self):
        self.assertEqual(self.load({"auto_hide": 0}).auto_hide, 0)


if __name__ == "__main__":
    unittest.main()
