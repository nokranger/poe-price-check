"""ทดสอบโหมดจำรูป (offline ล้วน — ไอคอนและหน้าจอสร้างขึ้นเอง ไม่ใช้รูปจากเกม)."""

import os
import random
import tempfile
import unittest

from poe_price.capture import Capture
from poe_price.client import parse_item_response, parse_response
from poe_price.config import AppConfig
from poe_price.icon_match import CELL, COARSE, Grid, IconLibrary, IconTemplate, find_grids, match_grid, shrink
from poe_price.icon_scan import IconRow, crop, fmt_compact, icon_index, pick_grids, scan_icons
from poe_price.icons import IconStore, allowed, cell_shape, download
from poe_price.models import PriceEntry, PriceSnapshot


def make_icon(key, w=1, h=1, seed=0):
    """ไอคอนสุ่ม: ก้อนสีขนาด 4px บนพื้นใส (ขอบใส 4px ให้เห็นพื้นหลังช่อง)."""
    rnd = random.Random(seed)
    pw, ph = w * CELL, h * CELL
    blocks = {}
    px = bytearray()
    for y in range(ph):
        for x in range(pw):
            if 4 <= x < pw - 4 and 4 <= y < ph - 4:
                b = blocks.setdefault((x // 4, y // 4), [rnd.randrange(256) for _ in range(3)])
                px += bytes((*b, 255))
            else:
                px += b"\0\0\0\0"
    return IconTemplate(key, w, h, bytes(px))


class Screen:
    """หน้าจอจำลอง: พื้นมืด + ตารางเส้นน้ำตาล + ของในช่อง."""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(bytes((10, 12, 14, 255)) * (w * h))

    def rect(self, x, y, w, h, bgr):
        for j in range(y, y + h):
            self.px[(j * self.w + x) * 4:(j * self.w + x + w) * 4] = bytes((*bgr, 255)) * w

    def grid(self, x, y, cols, rows, items=()):
        for icon, i, j in items:
            self.rect(x + i * CELL, y + j * CELL, icon.w * CELL, icon.h * CELL, (52, 6, 6))
        for i in range(cols + 1):
            self.rect(x + i * CELL, y, 1, rows * CELL + 1, (30, 52, 62))
        for j in range(rows + 1):
            self.rect(x, y + j * CELL, cols * CELL + 1, 1, (30, 52, 62))
        for icon, i, j in items:
            self.paste(icon, x + i * CELL, y + j * CELL)

    def paste(self, icon, x, y):
        pw = icon.w * CELL
        for j in range(icon.h * CELL):
            for i in range(pw):
                s = (j * pw + i) * 4
                if icon.pixels[s + 3]:
                    d = ((y + j) * self.w + x + i) * 4
                    self.px[d:d + 3] = icon.pixels[s:s + 3]

    @property
    def pixels(self):
        return bytes(self.px)


class TestFindGrids(unittest.TestCase):
    def test_finds_two_grids_at_different_offsets(self):
        s = Screen(900, 520)
        s.grid(21, 40, 12, 9)
        s.grid(450, 75, 12, 5)
        grids = find_grids(s.pixels, s.w, s.h)
        self.assertEqual({(g.cols, g.rows) for g in grids}, {(12, 9), (12, 5)})
        for g in grids:
            want = (21, 40) if g.rows == 9 else (450, 75)
            self.assertLessEqual(abs(g.x - want[0]), 1)
            self.assertLessEqual(abs(g.y - want[1]), 1)

    def test_measures_real_pitch_when_scale_is_slightly_off(self):
        # ขนาดหน้าต่างคลาดเล็กน้อย -> ช่องห่างกัน 32.3px แทน 32 ช่องท้ายต้องไม่เหลื่อม
        s = Screen(520, 260)
        for i in range(13):
            s.rect(round(30 + i * 32.3), 40, 1, 162, (30, 52, 62))
        for j in range(6):
            s.rect(30, round(40 + j * 32.3), 389, 1, (30, 52, 62))
        (grid,) = find_grids(s.pixels, s.w, s.h)
        self.assertEqual((grid.cols, grid.rows), (12, 5))
        x, y = grid.cell(11, 4)
        self.assertLessEqual(abs(x - (30 + 11 * 32.3)), 1.5)
        self.assertLessEqual(abs(y - (40 + 4 * 32.3)), 1.5)

    def test_no_grid_on_plain_or_noisy_screen(self):
        plain = Screen(400, 300)
        self.assertEqual(find_grids(plain.pixels, 400, 300), [])
        noise = random.Random(1).randbytes(400 * 300 * 4)
        self.assertEqual(find_grids(noise, 400, 300), [])


class TestMatchGrid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.icons = [make_icon(f"small{n}", seed=n) for n in range(6)]
        cls.icons += [make_icon(f"armour{n}", 2, 3, seed=50 + n) for n in range(3)]
        cls.library = IconLibrary(cls.icons)

    def scan(self, items, library=None):
        s = Screen(440, 260)
        s.grid(20, 30, 12, 6, items)
        hits = match_grid(s.pixels, s.w, s.h, Grid(20, 30, 12, 6), library or self.library)
        return {((h.x - 20) // CELL, (h.y - 30) // CELL): h.icons for h in hits}

    def test_identifies_single_and_multi_cell_items(self):
        found = self.scan([(self.icons[2], 0, 0), (self.icons[7], 1, 0), (self.icons[4], 5, 4)])
        self.assertEqual(found, {(0, 0): ("small2",), (1, 0): ("armour1",), (5, 4): ("small4",)})

    def test_unknown_item_is_not_guessed(self):
        self.assertEqual(self.scan([(make_icon("stranger", seed=999), 3, 3)]), {})

    def test_empty_cells_give_nothing(self):
        self.assertEqual(self.scan([]), {})

    def test_three_digit_stack_number_does_not_hide_item(self):
        icon = self.icons[3]
        s = Screen(440, 260)
        s.grid(20, 30, 12, 6, [(icon, 0, 0)])
        s.rect(22, 32, 17, 9, (255, 255, 255))  # แทนเลข 460 มุมซ้ายบน
        hits = match_grid(s.pixels, s.w, s.h, Grid(20, 30, 12, 6), self.library)
        self.assertEqual([h.icons for h in hits], [(icon.key,)])

    def test_reserved_item_with_gold_frame_and_badge(self):
        """ของที่จองไว้ใน Ritual: กรอบทองรอบช่อง + ตราวงกลมมุมขวาล่าง."""
        icon = self.icons[5]
        s = Screen(440, 260)
        s.grid(20, 30, 12, 6, [(icon, 4, 2)])
        x, y = 20 + 4 * CELL, 30 + 2 * CELL
        gold = (40, 130, 180)
        for rect in ((x + 1, y + 1, 30, 2), (x + 1, y + 29, 30, 2), (x + 1, y + 1, 2, 30), (x + 29, y + 1, 2, 30),
                     (x + 20, y + 20, 11, 11)):
            s.rect(*rect, gold)
        hits = match_grid(s.pixels, s.w, s.h, Grid(20, 30, 12, 6), self.library)
        self.assertEqual([h.icons for h in hits], [(icon.key,)])

    def test_near_identical_icons_are_reported_together(self):
        base = self.icons[0]
        twin = IconTemplate("twin", 1, 1, base.pixels)
        found = self.scan([(base, 0, 0)], IconLibrary([*self.icons, twin]))
        self.assertEqual(set(found[0, 0]), {"small0", "twin"})

    def test_offset_of_two_pixels_is_tolerated(self):
        s = Screen(440, 260)
        s.grid(20, 30, 12, 6, [(self.icons[1], 2, 2)])
        hits = match_grid(s.pixels, s.w, s.h, Grid(22, 29, 12, 6), self.library)
        self.assertEqual([h.icons for h in hits], [("small1",)])

    def test_more_identical_icons_than_the_shortlist_are_all_reported(self):
        base = self.icons[0]
        twins = [IconTemplate(f"twin{n}", 1, 1, base.pixels) for n in range(12)]
        library = IconLibrary([*self.icons, *twins])
        self.assertEqual(set(self.scan([(base, 0, 0)], library)[0, 0]), {"small0", *(t.key for t in twins)})
        self.assertEqual(len(library), len(self.icons) + len(twins))

    def test_large_item_whose_art_hides_its_first_cell(self):
        for w, h in ((2, 3), (2, 1)):
            icon = make_icon("hider", w, h, seed=77)
            px = bytearray(icon.pixels)
            rnd = random.Random(5)
            for y in range(0, CELL, 4):
                for x in range(0, CELL, 4):
                    block = bytes((rnd.randrange(256), rnd.randrange(256), rnd.randrange(256), 255)) * 4
                    for k in range(4):
                        at = ((y + k) * w * CELL + x) * 4
                        px[at:at + 16] = block
            icon = IconTemplate("hider", w, h, bytes(px))
            found = self.scan([(icon, 3, 2), (self.icons[1], 8, 0)], IconLibrary([*self.icons, icon]))
            self.assertEqual(found, {(3, 2): ("hider",), (8, 0): ("small1",)}, (w, h))

    def test_item_in_a_grid_flush_with_the_screen_edge(self):
        for x, y in ((0, 0), (640 - 12 * CELL - 1, 360 - 5 * CELL - 1)):
            with self.subTest(x=x, y=y):
                s = Screen(640, 360)
                s.grid(x, y, 12, 5, [(self.icons[0], 0, 0), (self.icons[1], 11, 4)])
                hits = match_grid(s.pixels, s.w, s.h, Grid(x, y, 12, 5), self.library)
                self.assertEqual({(h.x, h.y, h.icons) for h in hits},
                                 {(x, y, (self.icons[0].key,)),
                                  (x + 11 * CELL, y + 4 * CELL, (self.icons[1].key,))})


class TestShrink(unittest.TestCase):
    def test_is_the_floored_block_mean(self):
        rnd = random.Random(9)
        for step in (2, 4):
            w, h = 3 * step, 2 * step
            for px in (rnd.randbytes(w * h * 4), bytes((255,)) * (w * h * 4)):
                want = bytes(
                    sum(px[((y + dy) * w + x + dx) * 4 + c] for dy in range(step) for dx in range(step))
                    // step ** 2
                    for y in range(0, h, step) for x in range(0, w, step) for c in range(4))
                self.assertEqual(shrink(px, w, h, step), want)


class TestIconPrices(unittest.TestCase):
    def row(self, *entries):
        return IconRow(0, 0, 1, 1, tuple(str(i) for i in range(len(entries))), entries, 1.0)

    def test_single_price(self):
        self.assertEqual(self.row(PriceEntry(2.0, 600.0, 50.0)).price("divine"), (2.0, True))

    def test_shared_icon_shows_lowest_and_unsure(self):
        r = self.row(PriceEntry(2.0, 600.0), PriceEntry(0.5, 150.0))
        self.assertEqual(r.price("exalted"), (150.0, False))

    def test_shared_icon_with_similar_price_is_sure(self):
        self.assertEqual(self.row(PriceEntry(1.0, 1.0), PriceEntry(1.1, 1.1)).price("divine"), (1.0, True))

    def test_no_market_data(self):
        none = PriceEntry(0.0, 0.0, has_market_data=False)
        self.assertIsNone(self.row(none).price("divine"))
        self.assertEqual(self.row(none, PriceEntry(1.0, 1.0)).price("divine"), (1.0, False))

    def test_fmt_compact_stays_short(self):
        cases = {134054: "134k", 414.9: "415", 29.14: "29.1", 1.5: "1.5", 0.123: "0.12", 0.0003: "<.01", 0: "<.1"}
        for value, text in cases.items():
            self.assertEqual(fmt_compact(value), text)

    def test_index_groups_by_icon_and_uses_unique_bases(self):
        e = lambda v, icon: PriceEntry(v, v, v, icon=icon)  # noqa: E731
        snap = PriceSnapshot(
            prices={"chaos orb": e(1, "c"), "perfect chaos orb": e(9, "c"), "indigon": e(2, "i"),
                    "no picture": PriceEntry(1, 1, 1)},
            keys_by_length={},
            variants={"indigon|magus tiara": e(2, "i"), "indigon|runemastered": e(29, "i")})
        index = icon_index(snap)
        self.assertEqual(set(index["c"]), {"chaos orb", "perfect chaos orb"})
        self.assertEqual(set(index["i"]), {"indigon|magus tiara", "indigon|runemastered"})
        self.assertEqual(set(index), {"c", "i"})


class TestIconLinks(unittest.TestCase):
    def test_exchange_and_unique_responses_keep_icon(self):
        ex = parse_response('{"items":[{"id":"a","name":"Chaos Orb","image":"u1"}],'
                            '"lines":[{"id":"a","primaryValue":1}]}')
        self.assertEqual(ex["chaos orb"].icon, "u1")
        un = parse_item_response('{"lines":[{"name":"Indigon","baseType":"Tiara","icon":"u2","primaryValue":1}]}')
        self.assertEqual({e.icon for e in un.values()}, {"u2"})

    def test_only_two_https_hosts_are_allowed(self):
        self.assertTrue(allowed("https://assets.poe.ninja/a.webp"))
        self.assertTrue(allowed("https://web.poecdn.com/a.png"))
        for bad in ("http://web.poecdn.com/a.png", "https://evil.com/a.png", "file:///c:/a.png",
                    "https://web.poecdn.com.evil.com/a.png", "https://web.poecdn.com@evil.com/a.png"):
            self.assertFalse(allowed(bad))
            with self.assertRaises(ValueError):
                download(bad)

    def test_cell_shape(self):
        for size, want in {(47, 47): (1, 1), (94, 141): (2, 3), (47, 189): (1, 4), (188, 47): (4, 1),
                           (108, 108): (1, 1), (80, 80): (1, 1), (212, 420): (2, 4), (316, 212): (3, 2)}.items():
            self.assertEqual(cell_shape(*size), want)


class TestIconStore(unittest.TestCase):
    URL = "https://assets.poe.ninja/x.webp"

    def data(self):
        px = make_icon("x", seed=3).pixels
        return bytes((1, 1)) + px + shrink(px, CELL, CELL, CELL // COARSE)

    def test_downloads_once_then_reads_from_disk(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return b"raw"

        with tempfile.TemporaryDirectory() as folder:
            urls = [self.URL, self.URL, "https://evil.com/x.png"]
            self.assertEqual(len(IconStore(folder, fetch, lambda raw: self.data()).load(urls)), 1)
            self.assertEqual(len(IconStore(folder, fetch, lambda raw: self.data()).load(urls)), 1)
        self.assertEqual(calls, [self.URL])

    def test_failed_and_corrupt_files_are_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            def broken(url):
                raise OSError("offline")

            store = IconStore(folder, broken, lambda raw: self.data())
            self.assertEqual(len(store.load([self.URL])), 0)
            self.assertEqual(store.failed, 1)
            with open(store._path(self.URL), "wb") as f:
                f.write(b"\x01\x01half")
            self.assertEqual(len(IconStore(folder, lambda u: b"", lambda raw: self.data()).load([self.URL])), 1)


class TestScanIcons(unittest.TestCase):
    def test_crop(self):
        s = Screen(6, 4)
        s.rect(2, 1, 2, 2, (1, 2, 3))
        c = crop(Capture(s.pixels, 6, 4), 2, 1, 2, 2)
        self.assertEqual(c.pixels, bytes((1, 2, 3, 255)) * 4)

    def test_pick_grids_keeps_best_fitting_cell_size(self):
        ritual = (Grid(10, 10, 12, 9, 32.0, 32.0), None, 1.0)
        ritual_wrong_scale = (Grid(10, 10, 12, 9, 31.5, 31.6), None, 0.975)
        bag_partial = (Grid(500, 10, 7, 5, 32.4, 32.4), None, 1.0)
        bag = (Grid(488, 10, 12, 5, 32.0, 32.0), None, 0.975)
        picked = pick_grids([ritual, bag_partial, ritual_wrong_scale, bag])
        self.assertEqual({id(p) for p in picked}, {id(ritual), id(bag)})

    def test_blank_screen_has_no_grid(self):
        s = Screen(640, 360)
        self.assertEqual(scan_icons(Capture(s.pixels, 640, 360), IconLibrary(), {}), (0, []))


class TestIconKeyConfig(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return AppConfig.load(path)

    def test_default_and_conflict_with_old_settings(self):
        self.assertEqual(self.load("{}").icon_key, "F7")
        old = self.load('{"toggle_key": "F7", "currency_key": "F10"}')
        self.assertEqual((old.toggle_key, old.currency_key, old.icon_key), ("F7", "F10", "F11"))


if __name__ == "__main__":
    unittest.main()
