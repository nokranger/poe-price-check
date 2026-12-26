"""เทสต์: config เพี้ยนต้องเปิดได้, error หนึ่งครั้งต้องไม่ฆ่าปุ่มลัด, ราคาไม่ถูกปัดเศษ (offline)."""

import json
import os
import queue
import tempfile
import unittest
from unittest import mock

from poe_price.app import App
from poe_price.client import parse_response
from poe_price.clip_price import fmt_price, quote_item
from poe_price.config import AppConfig
from poe_price.item_text import parse_item_text
from poe_price.models import PriceEntry, PriceSnapshot


class ConfigTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "config.json")

    def load(self, body: bytes) -> AppConfig:
        with open(self.path, "wb") as f:
            f.write(body)
        return AppConfig.load(self.path)

    def test_broken_files_give_defaults(self):
        for body in (b"", b"[]", b"null", b"\xff\xfe", b'{"league": '):
            with self.subTest(body=body):
                self.assertEqual(self.load(body), AppConfig())

    def test_bad_value_only_resets_itself(self):
        cfg = self.load(json.dumps({
            "league": "Standard", "auto_hide": None, "window_alpha": "x", "text_scale": 999, "currency": "gold",
            "toggle_key": ["F1"], "region": [1, 2], "trade_enabled": "yes", "scan_interval": {},
        }).encode())
        self.assertEqual(cfg, AppConfig(league="Standard"))

    def test_refresh_minutes_must_be_an_offered_choice(self):
        for saved, used in ((10, 10), (60, 60), (1, 30), (7, 30), (None, 30)):
            with self.subTest(saved=saved):
                self.assertEqual(self.load(json.dumps({"refresh_minutes": saved}).encode()).refresh_minutes, used)

    def test_save_round_trip(self):
        cfg = AppConfig(league="ลีกทดสอบ", refresh_minutes=15, region=(1, 2, 3, 4))
        cfg.save(self.path)
        self.assertEqual(AppConfig.load(self.path), cfg)

    def test_interrupted_save_keeps_old_file(self):
        AppConfig(league="Standard").save(self.path)
        with mock.patch("poe_price.config.json.dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                AppConfig(league="Other").save(self.path)
        self.assertEqual(AppConfig.load(self.path).league, "Standard")


def make_app() -> App:
    app = App.__new__(App)  # ข้าม __init__ (เปิด Tk + repository จริง)
    app.config = AppConfig()
    app.overlay = mock.Mock()
    app.queue = queue.Queue()
    app._running, app._settings_event = True, None
    app._popup = app._icon_rows = app._last_rows = app._hotkeys = None
    app._showing = app._busy = app._no_prices = False
    app.shown = []
    app._status = app.shown.append
    return app


class PollTests(unittest.TestCase):
    def test_error_in_one_action_does_not_stop_the_loop(self):
        app = make_app()
        app._toggle = mock.Mock(side_effect=RuntimeError("boom"))
        app.stop = mock.Mock()
        app.queue.put(("toggle", None))
        app.queue.put(("quit", None))
        app._poll()
        app.stop.assert_called_once()
        app.overlay.root.after.assert_called_once_with(50, app._poll)

    def test_quit_does_not_reschedule(self):
        app = make_app()
        app.stop = lambda: setattr(app, "_running", False)
        app.queue.put(("quit", None))
        app._poll()
        app.overlay.root.after.assert_not_called()

    def test_unwritable_config_still_switches_currency(self):
        app = make_app()
        app.config.save = mock.Mock(side_effect=PermissionError("locked"))
        app.queue.put(("currency", None))
        app._poll()
        self.assertEqual(app.config.currency, "exalted")
        self.assertIn("บันทึก", app.shown[-1])


class RefetchTextTests(unittest.TestCase):
    def text(self, count, failed):
        app = make_app()
        app.repo = mock.Mock(types=("A", "B"), league="L", item_count=count)
        prices = {str(i): PriceEntry(1, 1) for i in range(count)}
        return app._refetch_text(PriceSnapshot(prices, {}, fetched_at=0.0, failed=failed))

    def refetch(self, **refresh):
        """รัน _refetch แล้วส่งผลเข้า _handle. คืนหน้าตั้งค่าจำลอง."""
        app = App.__new__(App)
        app.config, app.queue, app._no_prices = AppConfig(), queue.Queue(), False
        app.repo = mock.Mock(types=("Currency", "Runes"), league="L")
        app.repo.refresh = mock.Mock(**refresh)
        app._sync_leagues, app._status, app._settings_win = (lambda: None), mock.Mock(), mock.Mock()
        app._refetch()
        app._handle(*app.queue.get_nowait())
        app._status.assert_called_once()
        return app._settings_win

    def test_settings_window_is_told_when_refresh_finishes(self):
        entry = PriceEntry(1.0, 1.0, 1.0)
        for failed, want in (((), True), (("Runes",), False)):
            with self.subTest(failed=failed):
                snap = PriceSnapshot({"orb": entry}, {}, fetched_at=0.0, failed=failed)
                (_text, ok), _ = self.refetch(return_value=snap).refresh_done.call_args
                self.assertEqual(ok, want)

    def test_settings_window_is_told_when_refresh_breaks(self):
        (text, ok), _ = self.refetch(side_effect=RuntimeError("boom")).refresh_done.call_args
        self.assertIn("boom", text)
        self.assertFalse(ok)

    def test_reports_what_really_happened(self):
        self.assertIn("ดึงราคาใหม่แล้ว", self.text(3, ()))
        self.assertIn("พลาด 1 หมวด", self.text(3, ("A",)))
        self.assertIn("ใช้ราคาเดิม", self.text(3, ("A", "B")))
        self.assertIn("ไม่ได้", self.text(0, ("A", "B")))


class NoRoundingTests(unittest.TestCase):
    def test_cheap_stack_keeps_its_value(self):
        prices = parse_response(json.dumps({
            "items": [{"id": "a", "name": "Orb of Augmentation"}],
            "lines": [{"id": "a", "primaryValue": 0.0006921}],
            "core": {"primary": "divine", "rates": {"exalted": 310, "chaos": 27.6}},
        }))
        item = parse_item_text("Item Class: Stackable Currency\nRarity: Currency\nOrb of Augmentation\n"
                               "--------\nStack Size: 500/30")
        quote = quote_item(PriceSnapshot(prices, {}), item)
        self.assertAlmostEqual(quote.total("chaos"), 9.55098)
        self.assertEqual(fmt_price(quote.total("chaos")), "9.551")
        self.assertEqual(fmt_price(quote.total("exalted")), "107.3")

    def test_labels_stay_short_and_readable(self):
        cases = {0.1 * 3: "0.3", 1234.5678: "1,235", 0.00001697: "0.00001697",
                 134054.2: "134,054", 200.0: "200", 120000.0: "120,000", 0.0: "0"}
        for value, text in cases.items():
            with self.subTest(value=value):
                self.assertEqual(fmt_price(value), text)


if __name__ == "__main__":
    unittest.main()
