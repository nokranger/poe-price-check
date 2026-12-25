"""เทสต์การประหยัด CPU/RAM/GPU: เร็วขึ้นแต่ผลเท่าเดิม + ปล่อยของที่ไม่ใช้ (offline, ไม่เปิดหน้าต่างจริง)."""

import random
import unittest
from unittest import mock

from poe_price import app as app_module
from poe_price.app import App
from poe_price.icon_match import shrink
from poe_price.matcher import FUZZY_THRESHOLD, best_fuzzy, levenshtein


def plain_best_fuzzy(keys_by_length, name):
    """แบบตรงไปตรงมา ไม่มีทางลัด — ใช้เป็นคำตอบอ้างอิง."""
    best, best_score = None, FUZZY_THRESHOLD
    for length in range(max(0, len(name) - 3), len(name) + 4):
        for key in keys_by_length.get(length, ()):
            score = 1.0 - levenshtein(name, key) / max(len(name), len(key))
            if score > best_score:
                best, best_score = key, score
    return (best, best_score) if best is not None else None


class SameResultTests(unittest.TestCase):
    def test_fuzzy_shortcuts_never_change_the_answer(self):
        rnd = random.Random(7)
        words = ["greater", "lesser", "perfect", "orb", "rune", "essence", "of", "vision", "iron", "alloy"]
        keys = list(dict.fromkeys(" ".join(rnd.choices(words, k=rnd.randrange(2, 5))) for _ in range(150)))
        by_length = {}
        for key in keys:
            by_length.setdefault(len(key), []).append(key)
        hits = 0
        for _ in range(150):
            name = list(rnd.choice(keys))
            for _ in range(rnd.randrange(5)):
                name[rnd.randrange(len(name))] = rnd.choice("abcdeilo1 ")
            name = "".join(name)
            want = plain_best_fuzzy(by_length, name)
            hits += want is not None
            self.assertEqual(best_fuzzy(by_length, name), want, name)
        self.assertGreater(hits, 30)

    def test_levenshtein_limit(self):
        self.assertEqual(levenshtein("kitten", "sitting", 3), 3)
        self.assertGreater(levenshtein("kitten", "sitting", 1), 1)

    def test_shrink_is_block_average(self):
        rnd = random.Random(3)
        w, h, step = 16, 8, 4
        px = rnd.randbytes(w * h * 4)
        want = bytes(
            sum(px[((y + j) * w + x + i) * 4 + c] for j in range(step) for i in range(step)) // step ** 2
            for y in range(0, h, step) for x in range(0, w, step) for c in range(4))
        self.assertEqual(shrink(px, w, h, step), want)


class Clock:
    """นาฬิกาจำลองแทน root.after."""

    def __init__(self):
        self.now, self.jobs, self.last = 0, {}, 0

    def after(self, ms, fn):
        self.last += 1
        self.jobs[self.last] = (self.now + ms, fn)
        return self.last

    def after_cancel(self, job):
        self.jobs.pop(job, None)

    def advance(self, seconds):
        self.now += seconds * 1000
        for job, (due, fn) in sorted(self.jobs.items()):
            if due <= self.now and self.jobs.pop(job, None):
                fn()


def make_app() -> App:
    app = App.__new__(App)  # ข้าม __init__ (เปิด Tk + repository จริง)
    app.overlay = mock.Mock()
    app.overlay.root = Clock()
    app._status_timer = app._icon_timer = None
    app._busy = False
    return app


class ReleaseTests(unittest.TestCase):
    def test_status_fades_so_overlay_can_hide(self):
        app = make_app()
        app._status("ซ่อนแล้ว")
        app.overlay.root.advance(app_module._STATUS_SECONDS)
        app.overlay.clear_status.assert_called_once()

    def test_messages_the_user_must_see_stay_longer(self):
        for text in ("พร้อม! ได้ราคา", "⚠ ปุ่มลัดถูกโปรแกรมอื่นใช้อยู่: F8", "ลีก A จบแล้ว"):
            with self.subTest(text=text):
                app = make_app()
                app._status(text)
                app.overlay.root.advance(app_module._STATUS_SECONDS)
                app.overlay.clear_status.assert_not_called()
                app.overlay.root.advance(app_module._NOTICE_SECONDS - app_module._STATUS_SECONDS)
                app.overlay.clear_status.assert_called_once()

    def test_progress_status_stays_until_there_is_a_result(self):
        app = make_app()
        app._status("พร้อม!")
        app._status("กำลังอ่าน…")
        app.overlay.root.advance(600)
        app.overlay.clear_status.assert_not_called()

    def test_icon_library_is_dropped_only_after_a_quiet_period(self):
        app = make_app()
        app._icon_store = object()
        app._release_icons_later()
        app.overlay.root.advance(app_module._ICON_KEEP_SECONDS - 1)
        app._release_icons_later()  # กด F7 อีกรอบ = เริ่มนับใหม่
        app.overlay.root.advance(app_module._ICON_KEEP_SECONDS - 1)
        self.assertIsNotNone(app._icon_store)
        app.overlay.root.advance(1)
        self.assertIsNone(app._icon_store)

    def test_icon_library_kept_while_scanning(self):
        app = make_app()
        app._icon_store, app._busy = object(), True
        app._release_icons_later()
        app.overlay.root.advance(app_module._ICON_KEEP_SECONDS)
        self.assertIsNotNone(app._icon_store)


if __name__ == "__main__":
    unittest.main()
