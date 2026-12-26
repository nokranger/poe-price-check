"""เทสต์ตามจอที่เกมอยู่ + ขนาดตัวหนังสือ (ไม่แตะจอจริง — จำลองคำตอบของ Windows)."""

import queue
import unittest
from unittest import mock

from poe_price import capture, icon_scan
from poe_price.app import App
from poe_price.capture import Monitor
from poe_price.config import AppConfig
from poe_price.overlay import Overlay, OverlayItem

GAME, OTHER = 11, 22
LEFT_4K = Monitor(-3840, 0, 3840, 2160)  # จอสองอยู่ซ้ายจอหลัก = พิกัดติดลบ
MAIN = Monitor(0, 0, 1920, 1080)


class FakeUser32:
    """GAME อยู่จอซ้าย, ที่เหลืออยู่จอหลัก."""

    def __init__(self, front, found, minimized=False):
        self.front, self.found, self.minimized = front, found, minimized

    def GetForegroundWindow(self):
        return self.front

    def GetClassNameW(self, hwnd, buffer, _size):
        buffer.value = "POEWindowClass" if hwnd == GAME else "Chrome_WidgetWin_1"
        return 1

    def FindWindowW(self, _name, _title):
        return self.found

    def IsIconic(self, _hwnd):
        return self.minimized

    def MonitorFromWindow(self, hwnd, _flags):
        return 1 if hwnd == GAME else 2

    def GetMonitorInfoW(self, handle, ref):
        m, r = LEFT_4K if handle == 1 else MAIN, ref._obj.rcMonitor
        r.left, r.top, r.right, r.bottom = m.left, m.top, m.left + m.width, m.top + m.height
        return 1


class GameMonitorTests(unittest.TestCase):
    def monitor(self, **state):
        with mock.patch.object(capture, "_user32", FakeUser32(**state)):
            m = capture.game_monitor()
        return m.left, m.top, m.width, m.height

    def test_follows_the_game_even_when_another_window_is_in_front(self):
        left = (-3840, 0, 3840, 2160)
        self.assertEqual(self.monitor(front=GAME, found=GAME), left)
        self.assertEqual(self.monitor(front=OTHER, found=GAME), left)

    def test_without_a_visible_game_uses_the_main_screen(self):
        main = (0, 0, 1920, 1080)
        self.assertEqual(self.monitor(front=OTHER, found=None), main)
        self.assertEqual(self.monitor(front=None, found=None), main)
        self.assertEqual(self.monitor(front=OTHER, found=GAME, minimized=True), main)

    def test_captures_that_monitor(self):
        with mock.patch.object(capture, "capture_region") as region:
            capture.capture_screen(LEFT_4K)
        region.assert_called_once_with(-3840, 0, 3840, 2160)


def make_overlay(monitor, scale=1.0):
    """Overlay ที่ไม่เปิดหน้าต่าง. ตัวหนังสือกว้างตัวละครึ่งหนึ่งของขนาด, ไอคอนกว้างเท่าความสูง."""

    class Fonts(dict):
        def get(self, size):
            return mock.Mock(measure=lambda text: len(text) * size // 2, metrics=lambda _name: size)

    o = Overlay.__new__(Overlay)
    o.monitor, o._text_scale, o._measures = monitor, scale, Fonts()
    o._icon = lambda unit, target: mock.Mock(width=lambda: target) if unit else None
    return o


class OverlaySizeTests(unittest.TestCase):
    def test_text_grows_with_screen_and_user_choice(self):
        for monitor, scale, want in (
            (MAIN, 1.0, 16), (MAIN, 1.5, 24), (LEFT_4K, 1.0, 32), (LEFT_4K, 1.5, 48),
            (Monitor(0, 0, 1920, 1080, dpi=120), 1.0, 20), (Monitor(0, 0, 1280, 720), 1.0, 16),
        ):
            with self.subTest(monitor=monitor, scale=scale):
                self.assertEqual(make_overlay(monitor, scale).px(16), want)

    def test_desktop_position_becomes_position_on_that_screen(self):
        self.assertEqual(make_overlay(LEFT_4K).local(-3740, 50), (100, 50))

    def fit(self, text, scale, slot=52.7):
        size, icon, _line = make_overlay(MAIN, scale)._fit_slot(OverlayItem(0, 0, text, unit="divine", slot=slot))
        return size, icon is not None

    def test_label_in_a_slot(self):
        self.assertEqual(self.fit("1.5", 1.0), (12, True))
        self.assertEqual(self.fit("0.013", 1.0), (12, True))
        # เลือกตัวใหญ่: พอมีที่ก็เก็บไอคอน, ไม่พอตัดไอคอน, ยังไม่พอค่อยลดขนาด
        self.assertEqual(self.fit("12", 1.5), (18, True))
        self.assertEqual(self.fit("0.27", 1.5), (18, False))
        size, icon = self.fit("0.013+", 2.0)
        self.assertFalse(icon)
        self.assertTrue(12 < size < 24)


class AppMonitorTests(unittest.TestCase):
    def test_icon_scan_gets_window_position_inside_the_captured_screen(self):
        app = App.__new__(App)
        app.queue, app._busy = queue.Queue(), True
        app.repo, app._icon_store = mock.Mock(), mock.Mock()
        app._icon_store.load.return_value = [1]
        app._dump_icons = mock.Mock()
        with mock.patch.object(icon_scan, "icon_index", return_value={"i": {}}), \
                mock.patch.object(icon_scan, "scan_icons", return_value=(1, [])) as scan, \
                mock.patch.object(capture, "capture_screen", return_value="ภาพ") as shot, \
                mock.patch.object(capture, "foreground_window_rect", return_value=(-3840, 40, 3840, 2120)):
            app._icon_scan_once(LEFT_4K)
        shot.assert_called_once_with(LEFT_4K)
        self.assertEqual(scan.call_args.args[3], (0, 40, 3840, 2120))
        self.assertEqual(app.queue.get_nowait(), ("show_icons", (1, [])))

    def test_scan_captures_the_screen_the_overlay_moved_to(self):
        app = App.__new__(App)
        app.config, app.overlay, app._status = AppConfig(), mock.Mock(), mock.Mock()
        app._showing = app._busy = False
        with mock.patch.object(capture, "game_monitor", return_value=LEFT_4K), \
                mock.patch("poe_price.app.threading.Thread") as thread:
            app._toggle()
        app.overlay.move_to.assert_called_once_with(LEFT_4K)
        self.assertEqual(thread.call_args.kwargs["args"], (LEFT_4K,))


class TextScaleConfigTests(unittest.TestCase):
    def test_every_choice_has_a_name_in_settings(self):
        from poe_price.config import TEXT_SCALE_CHOICES
        from poe_price.settings import _TEXT_SCALE_LABELS

        self.assertEqual(tuple(_TEXT_SCALE_LABELS), TEXT_SCALE_CHOICES)
        self.assertIn(AppConfig().text_scale, TEXT_SCALE_CHOICES)


if __name__ == "__main__":
    unittest.main()
