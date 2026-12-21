"""เทสต์ราคาเทรด GGG — แทน HTTP ด้วยของปลอม ไม่ยิงเน็ตจริง."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.models import PriceEntry, PriceSnapshot
from poe_price.trade import (
    RateLimiter,
    TradeClient,
    TradeError,
    currency_names,
    listing_prices,
    summarize,
    unique_query,
)

SNAP = PriceSnapshot(
    prices={
        "divine orb": PriceEntry(1.0, 300.0, 25.0),
        "exalted orb": PriceEntry(1 / 300, 1.0, 0.1),
    },
    keys_by_length={},
)
STATIC = {"result": [{"id": "Currency", "entries": [
    {"id": "divine", "text": "Divine Orb"}, {"id": "exalted", "text": "Exalted Orb"},
    {"id": "wisdom", "text": "Scroll of Wisdom"},  # ไม่มีราคาใน snapshot -> แปลงไม่ได้
]}]}


def _fetch_result(prices):
    return {"result": [{"listing": {"price": p}} for p in prices]}


class FakeHttp:
    """ตอบตาม URL ที่ขอ + บันทึกว่าโดนเรียกกี่ครั้ง."""

    def __init__(self, search=None, fetch=None, status=200, headers=None):
        self.calls = []
        self.search = search or {"id": "q1", "result": ["a", "b", "c"], "total": 2460}
        self.fetch = fetch or _fetch_result([
            {"amount": 400, "currency": "divine"},
            {"amount": 420, "currency": "divine"},
            {"amount": 99, "currency": "wisdom"},
        ])
        self.status = status
        self.headers = headers or {}

    def __call__(self, method, url, body, timeout):
        self.calls.append((method, url, body))
        if "/data/static" in url:
            obj = STATIC
        elif "/search/" in url:
            obj = self.search
        else:
            obj = self.fetch
        return self.status, self.headers, json.dumps(obj).encode()


class TestPureParts(unittest.TestCase):
    def test_query_uses_instant_buyout_and_corrupted_filter(self):
        q = unique_query("Mageblood", "Utility Belt", corrupted=True)
        self.assertEqual(q["query"]["status"]["option"], "securable")
        self.assertEqual(q["query"]["name"], "Mageblood")
        self.assertEqual(q["query"]["type"], "Utility Belt")
        self.assertEqual(q["query"]["filters"]["misc_filters"]["filters"]["corrupted"]["option"], "true")
        self.assertEqual(q["sort"], {"price": "asc"})

    def test_currency_names(self):
        self.assertEqual(currency_names(STATIC)["divine"], "Divine Orb")

    def test_listing_prices_skips_unpriced(self):
        obj = {"result": [{"listing": {"price": {"amount": 5, "currency": "divine"}}},
                          {"listing": {}}, None, {"listing": {"price": {"amount": 0, "currency": "x"}}}]}
        self.assertEqual(listing_prices(obj), [(5.0, "divine")])

    def test_summarize_median_and_unconvertible_dropped(self):
        names = currency_names(STATIC)
        price = summarize([(400, "divine"), (99, "wisdom"), (420, "divine"), (150000, "exalted")],
                          names, SNAP, total=10)
        self.assertEqual(price.count, 3)          # wisdom แปลงไม่ได้ -> ตัดทิ้ง
        self.assertEqual(price.low_divine, 400)
        self.assertEqual(price.divine_value, 420)  # [400, 420, 500] -> 420

    def test_summarize_nothing_convertible(self):
        self.assertIsNone(summarize([(99, "wisdom")], currency_names(STATIC), SNAP, total=1))


class TestRateLimiter(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.limiter = RateLimiter(clock=lambda: self.now)

    def test_quota_used_up_blocks_for_period(self):
        self.limiter.update({"x-rate-limit-rules": "Ip", "x-rate-limit-ip": "5:10:60,15:60:300",
                             "x-rate-limit-ip-state": "5:10:0,5:60:0"})
        self.assertEqual(self.limiter.remaining(), 10)

    def test_restricted_blocks_for_penalty(self):
        self.limiter.update({"x-rate-limit-rules": "Ip", "x-rate-limit-ip": "5:10:60",
                             "x-rate-limit-ip-state": "6:10:60"})
        self.assertEqual(self.limiter.remaining(), 60)

    def test_under_quota_no_block(self):
        self.limiter.update({"x-rate-limit-rules": "Ip", "x-rate-limit-ip": "5:10:60",
                             "x-rate-limit-ip-state": "1:10:0"})
        self.assertEqual(self.limiter.remaining(), 0)

    def test_garbage_headers_ignored(self):
        self.limiter.update({"x-rate-limit-rules": "Ip", "x-rate-limit-ip": "nonsense"})
        self.assertEqual(self.limiter.remaining(), 0)


class TestTradeClient(unittest.TestCase):
    def setUp(self):
        self.now = 0.0

    def _client(self, http):
        return TradeClient(http=http, clock=lambda: self.now, sleep=lambda s: None)

    def test_price_unique_end_to_end(self):
        http = FakeHttp()
        price = self._client(http).price_unique("Std", "Mageblood", "Utility Belt", False, SNAP)
        self.assertEqual(price.divine_value, 410)   # median ของ 400, 420
        self.assertEqual(price.total, 2460)
        search = next(c for c in http.calls if "/search/" in c[1])
        self.assertEqual(search[0], "POST")
        self.assertEqual(json.loads(search[2])["query"]["name"], "Mageblood")

    def test_result_cached(self):
        http = FakeHttp()
        client = self._client(http)
        client.price_unique("Std", "Mageblood", "Utility Belt", False, SNAP)
        n = len(http.calls)
        self.now += 60
        client.price_unique("Std", "Mageblood", "Utility Belt", False, SNAP)
        self.assertEqual(len(http.calls), n)  # ไม่ยิงซ้ำภายใน 10 นาที

    def test_no_listings_returns_none_without_fetch(self):
        http = FakeHttp(search={"id": "q", "result": [], "total": 0})
        self.assertIsNone(self._client(http).price_unique("Std", "X", "Y", False, SNAP))
        self.assertFalse(any("/fetch/" in c[1] for c in http.calls))

    def test_429_raises_and_blocks_next_call(self):
        http = FakeHttp(status=429, headers={"retry-after": "120"})
        client = self._client(http)
        with self.assertRaises(TradeError):
            client.price_unique("Std", "Mageblood", "Utility Belt", False, SNAP)
        n = len(http.calls)
        with self.assertRaises(TradeError):  # ยังติดโทษอยู่ -> ไม่ยิงเลย
            client.price_unique("Std", "Mageblood", "Utility Belt", False, SNAP)
        self.assertEqual(len(http.calls), n)

    def test_403_and_bad_json_are_trade_errors(self):
        with self.assertRaises(TradeError):
            self._client(FakeHttp(status=403)).price_unique("Std", "A", "B", False, SNAP)

        def html(method, url, body, timeout):
            return 200, {}, b"<html>cloudflare</html>"
        with self.assertRaises(TradeError):
            self._client(html).price_unique("Std", "A", "B", False, SNAP)

    def test_network_error_is_trade_error(self):
        def boom(method, url, body, timeout):
            raise OSError("connection reset")
        with self.assertRaises(TradeError):
            self._client(boom).price_unique("Std", "A", "B", False, SNAP)


if __name__ == "__main__":
    unittest.main()
