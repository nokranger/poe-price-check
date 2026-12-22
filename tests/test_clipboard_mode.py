"""เทสต์ว่าโหมด Ctrl+C เปิดอ่าน clipboard เฉพาะตอนเกมอยู่หน้าสุด (ไม่แตะ clipboard จริง)."""

import unittest
from unittest import mock

from poe_price import capture, clipboard
from poe_price.app import App
from poe_price.config import AppConfig


class ClipboardModeTests(unittest.TestCase):
    def setUp(self):
        self.app = App.__new__(App)  # ข้าม __init__ (เปิด Tk จริง)
        self.app.config = AppConfig(clipboard_mode=True)
        self.app._running = False
        self.app._clip_seq = None
        self.app._on_clipboard = mock.Mock()

    def poll(self, sequence, in_game):
        with mock.patch.object(clipboard, "clipboard_sequence", lambda: sequence), \
                mock.patch.object(capture, "game_in_foreground", lambda: in_game):
            self.app._poll_clipboard()

    def test_text_copied_in_game_is_read_once(self):
        self.poll(1, True)  # ของที่ค้างอยู่ก่อนเปิดโปรแกรม
        self.poll(2, True)
        self.poll(2, True)
        self.app._on_clipboard.assert_called_once_with()

    def test_text_copied_elsewhere_is_never_read(self):
        self.poll(1, True)
        self.poll(2, False)
        self.poll(2, True)  # สลับกลับเข้าเกมแล้วก็ยังไม่อ่านย้อนหลัง
        self.app._on_clipboard.assert_not_called()

    def test_game_is_recognised_by_window_class_not_title(self):
        for name, want in (("POEWindowClass", True), ("Chrome_WidgetWin_1", False)):
            def class_name(_hwnd, buffer, _size, name=name):
                buffer.value = name
                return len(name)

            user32 = mock.Mock(GetForegroundWindow=lambda: 1, GetClassNameW=class_name)
            with mock.patch.object(capture, "_user32", user32):
                self.assertEqual(capture.game_in_foreground(), want)


if __name__ == "__main__":
    unittest.main()
