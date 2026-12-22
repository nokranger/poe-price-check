"""เทสต์ทางเข้าหน้าตั้งค่า: เปลี่ยนปุ่มได้ + เปิดโปรแกรมซ้ำ = ขอเปิดหน้าตั้งค่า."""

import json
import os
import tempfile
import unittest
from unittest import mock

from poe_price import app
from poe_price.config import AppConfig


class SettingsKeyTests(unittest.TestCase):
    def load(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            return AppConfig.load(path)

    def test_old_config_keeps_f8(self):
        self.assertEqual(self.load({}).settings_key, "F8")

    def test_changed_key_is_kept(self):
        self.assertEqual(self.load({"settings_key": "F10"}).settings_key, "F10")

    def test_icon_key_never_collides_with_settings_key(self):
        cfg = self.load({"settings_key": "F7"})
        self.assertEqual((cfg.settings_key, cfg.icon_key), ("F7", "F10"))


class RelaunchTests(unittest.TestCase):
    def setUp(self):
        # ชื่อเฉพาะของเทสต์ ไม่ไปสะกิดโปรแกรมจริงที่อาจเปิดอยู่ในเครื่อง
        patch = mock.patch.object(app, "_SETTINGS_EVENT_NAME", f"PoePriceCheck_Test_{os.getpid()}")
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_running_app_falls_back(self):
        self.assertFalse(app._ask_running_app_for_settings())
        self.assertFalse(app._settings_requested(None))

    def test_relaunch_requests_settings_once(self):
        import ctypes

        event = app._create_settings_event()
        self.addCleanup(ctypes.windll.kernel32.CloseHandle, ctypes.c_void_p(event))
        self.assertFalse(app._settings_requested(event))
        self.assertTrue(app._ask_running_app_for_settings())
        self.assertTrue(app._settings_requested(event))
        self.assertFalse(app._settings_requested(event))


class ReservedHotkeyTests(unittest.TestCase):
    def ready_text(self, failed):
        a = app.App.__new__(app.App)
        a.config = AppConfig()
        a.repo = mock.Mock(league="Test", item_count=1189)
        a._hotkeys = mock.Mock(failed=failed)
        a._hotkeys.wait_ready.return_value = True
        return a._ready_text(None)

    def test_warning_survives_the_ready_message(self):
        text = self.ready_text({app._HK_SETTINGS})
        self.assertIn("ถูกโปรแกรมอื่นใช้อยู่: F8", text)
        self.assertIn("พร้อม!", text)

    def test_no_warning_when_all_keys_work(self):
        self.assertNotIn("ถูกโปรแกรมอื่นใช้อยู่", self.ready_text(set()))


class SettingsExeTests(unittest.TestCase):
    def test_only_the_settings_copy_opens_settings(self):
        folder = r"D:\Settings\PoE Price Check"
        self.assertTrue(app._is_settings_exe(folder + r"\Settings - PoE Price Check.exe"))
        self.assertFalse(app._is_settings_exe(folder + r"\PoE Price Check.exe"))
        self.assertFalse(app._is_settings_exe(r"C:\Python313\python.exe"))


if __name__ == "__main__":
    unittest.main()
