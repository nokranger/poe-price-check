"""เทสต์ Ctrl+C จากเกมภาษาไทย (offline). THAI_UNIQUE คัดลอกจากเกมจริง; อันอื่นประกอบจากคำแปลของ GGG."""

import unittest

from poe_price.clip_price import quote_item
from poe_price.item_text import parse_item_text
from poe_price.models import PriceEntry, PriceSnapshot
from poe_price.normalizer import normalize
from poe_price.thai_names import THAI_TO_ENGLISH

THAI_UNIQUE = """ชนิดไอเทม: ไม้กายสิทธิ์
ความหายาก: ยูนิค
Grasp of Undeath
Galvanic Wand
--------
ต้องการ: เลเวล 25, 46 Int
--------
เลเวลไอเทม: 65
--------
ให้สกิล: ลักมานา เลเวล 14
"""


def simple(rarity, name, *lines):
    return "\n".join(["ชนิดไอเทม: x", f"ความหายาก: {rarity}", name, "--------", *lines])


def snapshot(*names):
    prices = {normalize(n): PriceEntry(2.0, 4.0, 8.0) for n in names}
    by_length = {}
    for key in prices:
        by_length.setdefault(len(key), []).append(key)
    return PriceSnapshot(prices, by_length)


class ThaiClientTests(unittest.TestCase):
    def test_unique_from_the_real_game(self):
        item = parse_item_text(THAI_UNIQUE)
        self.assertEqual((item.rarity, item.name, item.base_type), ("Unique", "Grasp of Undeath", "Galvanic Wand"))
        self.assertFalse(item.unidentified or item.corrupted)
        self.assertEqual(quote_item(snapshot("Grasp of Undeath"), item).total("divine"), 2.0)

    def test_thai_named_stack_is_priced_by_english_name(self):
        item = parse_item_text(simple("เงินตรา", "Orb of Transmutation ชั้นสูง", "ขนาดกอง: 1,200/40"))
        self.assertEqual((item.name, item.stack), ("Greater Orb of Transmutation", 1200))
        self.assertEqual(quote_item(snapshot(item.name), item).total("divine"), 2400.0)

    def test_uncut_gem_level_on_its_own_line(self):
        item = parse_item_text(simple("เงินตรา", "หินพลังวิญญาณหยาบ", "เลเวล: 19").replace("x", "หินหยาบ", 1))
        self.assertEqual((item.name, item.gem_level), ("Uncut Spirit Gem", 19))
        self.assertEqual(quote_item(snapshot("Uncut Spirit Gem (Level 19)"), item).total("divine"), 2.0)

    def test_unidentified_unique_and_rare_are_not_priced(self):
        self.assertTrue(parse_item_text(simple("ยูนิค", "Utility Belt")).unidentified)
        quote = quote_item(snapshot("Gold Ring"), parse_item_text(simple("แรร์", "Doom Loop\nGold Ring")))
        self.assertIsNone(quote.total("divine"))

    def test_name_table(self):
        self.assertGreater(len(THAI_TO_ENGLISH), 500)
        self.assertTrue(all(en.isascii() or "ö" in en for en in THAI_TO_ENGLISH.values()))


if __name__ == "__main__":
    unittest.main()
