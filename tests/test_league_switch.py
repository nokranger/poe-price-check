"""เทสต์การเปลี่ยนลีกใน App (ไม่เปิดหน้าต่างจริง ไม่ต่อเน็ต)."""

import queue
import unittest
from unittest import mock

from poe_price import client
from poe_price.app import App
from poe_price.config import AppConfig
from poe_price.leagues import League, LeagueIndex
from poe_price.repository import PriceRepository


def make_app(league):
    app = App.__new__(App)  # ข้าม __init__ (เปิด Tk จริง)
    app.config = AppConfig(league=league)
    app.config.save = lambda *a: None
    app.repo = PriceRepository(league=league)
    app.queue = queue.Queue()
    app.overlay = mock.Mock()
    app._status = lambda text: None
    app._settings_event = app._hide_timer = app._popup = app._icon_rows = None
    app._running = False
    app._showing = True  # มีราคาโชว์อยู่บนจอ
    return app


def index(on_read=lambda: None):
    class Index(LeagueIndex):
        def successor(self, league):
            on_read()
            return super().successor(league)

    return Index(current=(League("Current", False), League("Other", False)), ended=(League("Ended", False),))


class LeagueSwitchTests(unittest.TestCase):
    def sync(self, app, league_index):
        with mock.patch.object(client, "fetch_league_index", lambda: league_index):
            switched_from = app._sync_leagues()
        app._poll()
        return switched_from

    def test_ended_league_moves_to_the_current_one(self):
        app = make_app("Ended")
        self.assertEqual(self.sync(app, index()), "Ended")
        self.assertEqual((app.repo.league, app.config.league), ("Current", "Current"))

    def test_league_picked_while_the_old_one_is_being_replaced_is_kept(self):
        app = make_app("Ended")

        def pick_other():  # ผู้ใช้กดบันทึก หลังโปรแกรมอ่านลีกเดิมไปแล้วแต่ยังไม่ได้ย้าย
            app.config.league = app.repo.league = "Other"

        self.assertIsNone(self.sync(app, index(on_read=pick_other)))
        self.assertEqual((app.repo.league, app.config.league), ("Other", "Other"))

    def test_prices_of_the_old_league_leave_the_screen(self):
        app = make_app("Ended")
        self.sync(app, index())
        app.overlay.clear.assert_called_once_with()

        app = make_app("Current")
        app._refresh_now = lambda: None
        app._apply_settings({**vars(app.config), "league": "Other"})
        app.overlay.clear.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
