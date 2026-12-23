"""เทสต์รอบดึงราคา: ราคาไม่ปนลีก, หมวดที่พลาดใช้ราคาเดิม, ลองใหม่, ตั้งรอบเวลาได้ (offline)."""

import threading
import unittest
from unittest import mock

from poe_price import repository
from poe_price.client import PriceFetchError
from poe_price.models import PriceEntry
from poe_price.repository import RETRY_SECONDS, PriceRepository

TYPES = ("Currency", "Runes")


class FakeNinja:
    def __init__(self):
        self.down: set[str] = set()
        self.calls: list[tuple[str, str]] = []

    def __call__(self, league, exchange_type, timeout):
        self.calls.append((league, exchange_type))
        if exchange_type in self.down:
            raise PriceFetchError(f"{exchange_type}: HTTP 503")
        return {f"{league} {exchange_type}".lower(): PriceEntry(1.0, 1.0, 1.0)}


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.ninja = FakeNinja()
        patch = mock.patch.object(repository, "fetch_type", self.ninja)
        patch.start()
        self.addCleanup(patch.stop)
        self.repo = PriceRepository("old", types=TYPES)
        self.addCleanup(self.repo.stop)

    def keys(self):
        return sorted(self.repo.snapshot.prices)

    def test_failed_category_keeps_previous_prices(self):
        self.repo.fetch()
        self.ninja.down = {"Currency"}
        snap = self.repo.fetch()
        self.assertEqual(self.keys(), ["old currency", "old runes"])
        self.assertEqual(snap.failed, ("Currency",))

    def test_total_failure_keeps_prices_and_their_time(self):
        before = self.repo.fetch()
        self.ninja.down = set(TYPES)
        snap = self.repo.fetch()
        self.assertEqual((snap.prices, snap.fetched_at, snap.failed),
                         (before.prices, before.fetched_at, TYPES))

    def test_changing_league_never_shows_old_prices(self):
        self.repo.fetch()
        self.ninja.down = set(TYPES)
        self.repo.league = "new"
        self.assertEqual(self.keys(), [])
        self.repo.fetch()
        self.assertEqual(self.keys(), [])

    def test_late_result_of_old_league_is_dropped(self):
        started, release = threading.Event(), threading.Event()

        def slow(league, exchange_type, timeout):
            if league == "old":
                started.set()
                release.wait(5)
            return self.ninja(league, exchange_type, timeout)

        with mock.patch.object(repository, "fetch_type", slow):
            worker = threading.Thread(target=self.repo.fetch)
            worker.start()
            self.assertTrue(started.wait(5))
            self.repo.league = "new"
            self.repo.fetch()
            release.set()
            worker.join(5)
        self.assertEqual(self.keys(), ["new currency", "new runes"])

    def test_quick_retry_does_not_discard_slower_full_round(self):
        # รอบเต็มเริ่มก่อนแต่ช้า, รอบลองใหม่เฉพาะ Runes เริ่มทีหลังแต่เสร็จก่อน
        both_waiting, release = threading.Barrier(3), threading.Event()
        retrying = []

        def fetch(league, exchange_type, timeout):
            if retrying:
                return {exchange_type.lower(): PriceEntry(2.0, 2.0)}
            both_waiting.wait(5)
            release.wait(5)
            return {exchange_type.lower(): PriceEntry(1.0, 1.0)}

        with mock.patch.object(repository, "fetch_type", fetch):
            worker = threading.Thread(target=self.repo.fetch)
            worker.start()
            both_waiting.wait(5)
            retrying.append(True)
            self.repo.fetch(("Runes",))
            release.set()
            worker.join(5)
        prices = self.repo.snapshot.prices
        self.assertEqual(prices["runes"].divine_value, 2.0)      # ผลใหม่กว่าไม่ถูกทับ
        self.assertIn("currency", prices)                        # รอบเต็มไม่ถูกทิ้ง

    def test_retry_only_asks_for_failed_categories(self):
        self.ninja.down = {"Runes"}
        self.repo.start_auto_refresh(300)
        self.assertLessEqual(self.repo._timer.interval, RETRY_SECONDS)
        self.ninja.down, self.ninja.calls = set(), []
        self.repo._tick()
        self.assertEqual(self.ninja.calls, [("old", "Runes")])
        self.assertEqual(self.keys(), ["old currency", "old runes"])
        self.assertGreater(self.repo._timer.interval, 290)

    def test_retry_backs_off_but_not_past_the_normal_round(self):
        self.ninja.down = {"Runes"}
        self.repo.start_auto_refresh(300)
        waits = [self.repo._timer.interval]
        for _ in range(3):
            self.repo._tick()
            waits.append(self.repo._timer.interval)
        self.assertEqual(waits[:3], [60, 120, 240])
        self.assertLessEqual(waits[3], 300)

    def test_full_round_when_due_even_if_one_category_keeps_failing(self):
        self.ninja.down = {"Runes"}
        self.repo.start_auto_refresh(300)
        self.repo._full_at -= 300
        self.ninja.calls = []
        self.repo._tick()
        self.assertEqual(sorted(t for _, t in self.ninja.calls), sorted(TYPES))

    def test_new_interval_replaces_running_timer(self):
        self.repo.start_auto_refresh(600)
        old = self.repo._timer
        self.repo.set_refresh_interval(300)
        self.assertTrue(old.finished.is_set())  # ตัวเดิมถูกยกเลิก
        self.assertTrue(290 < self.repo._timer.interval <= 300)

    def test_stopped_repo_does_not_schedule_again(self):
        self.repo.start_auto_refresh(300)
        self.repo.stop()
        self.repo._tick()
        self.assertIsNone(self.repo._timer)


if __name__ == "__main__":
    unittest.main()
