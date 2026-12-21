"""เทสต์ PriceRepository.fetch — แทน fetch_type ด้วยของปลอม ไม่ยิงเน็ตจริง."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price import repository
from poe_price.client import PriceFetchError, variant_key
from poe_price.models import PriceEntry
from poe_price.repository import PriceRepository


def _fake_fetch(data):
    def fetch(league, exchange_type, timeout):
        value = data[exchange_type]
        if isinstance(value, Exception):
            raise value
        return value
    return fetch


class TestFetchMerge(unittest.TestCase):
    def test_earlier_type_wins_on_duplicate_name(self):
        # exchange (มาก่อน) ต้องชนะยูนีคแบบคร่าว ๆ ที่ชื่อชนกัน ไม่ว่า thread ไหนเสร็จก่อน
        data = {
            "Fragments": {"shared name": PriceEntry(1.0, 1.0, 1.0)},
            "UniqueTablets": {"shared name": PriceEntry(99.0, 99.0, 99.0),
                              "only unique": PriceEntry(2.0, 2.0, 2.0)},
        }
        repo = PriceRepository(league="X", types=("Fragments", "UniqueTablets"))
        with mock.patch.object(repository, "fetch_type", _fake_fetch(data)):
            snap = repo.fetch()
        self.assertEqual(snap.prices["shared name"].divine_value, 1.0)
        self.assertEqual(snap.prices["only unique"].divine_value, 2.0)

    def test_variant_keys_go_to_snapshot_variants(self):
        data = {"UniqueArmours": {"indigon": PriceEntry(0.5, 1, 1),
                                  variant_key("Indigon", "Magus Tiara"): PriceEntry(0.5, 1, 1)}}
        repo = PriceRepository(league="X", types=("UniqueArmours",))
        with mock.patch.object(repository, "fetch_type", _fake_fetch(data)):
            snap = repo.fetch()
        self.assertEqual(list(snap.prices), ["indigon"])  # OCR ไม่เห็น key แยกฐาน
        self.assertIn(variant_key("Indigon", "Magus Tiara"), snap.variants)

    def test_failed_type_skipped(self):
        data = {
            "Currency": {"divine orb": PriceEntry(1.0, 300.0, 25.0)},
            "UniqueWeapons": PriceFetchError("UniqueWeapons: HTTP 404"),
        }
        repo = PriceRepository(league="X", types=("Currency", "UniqueWeapons"))
        with mock.patch.object(repository, "fetch_type", _fake_fetch(data)):
            snap = repo.fetch()
        self.assertEqual(list(snap.prices), ["divine orb"])


if __name__ == "__main__":
    unittest.main()
