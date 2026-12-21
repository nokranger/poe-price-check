"""ราคาเทรดจริงจาก Trade API ของ GGG (pathofexile.com) — ใช้กับยูนีคในโหมด Ctrl+C.

**ปิดไว้เป็นค่าเริ่มต้น** — ผู้ใช้ต้องเปิดเองในหน้าตั้งค่า. ถามเฉพาะตอนผู้เล่นกด Ctrl+C
บนยูนีคเอง (1 ชิ้น = ค้น 1 ครั้ง + ดึงรายการ 1 ครั้ง) ไม่วนถามเอง.

ความสุภาพ/ความปลอดภัย:
  - ไม่ส่ง cookie / POESESSID / ข้อมูลบัญชีใด ๆ — ใช้แค่ข้อมูลที่เว็บเทรดเปิดให้ทุกคนดู
  - User-Agent บอกชื่อโปรแกรมตรง ๆ (ไม่ปลอมเป็นเบราว์เซอร์)
  - เคารพ rate limit ตาม header X-Rate-Limit-* ของ GGG + Retry-After ตอนโดน 429
  - cache ผล 10 นาที, ไม่เก็บชื่อบัญชี/ข้อความ whisper ของผู้ขาย, ไม่ส่งคำสั่งซื้อขายใด ๆ

ค้นแบบ status "securable" (= Instant Buyout ซื้อได้ทันที) เพราะเป็นราคาที่ซื้อได้จริง;
"online" ของ PoE2 นับแค่คนที่เปิดขายแบบตัวต่อตัว (เช่น Mageblood: online 5 ชิ้น vs securable 2,460).
เรียงราคาถูกสุดก่อน เอา 10 ชิ้นแรกที่แปลงเป็น divine ได้ แล้วใช้ค่ากลาง (median) —
ตัดราคาป่วน ๆ ที่ตั้งเป็นของแปลก ๆ (เช่น waystone/wisdom) ทิ้ง เพราะแปลงค่าไม่ได้.

endpoint (ตรวจสอบกับของจริง ธ.ค. 2026):
  POST /api/trade2/search/poe2/<league>          -> {id, result:[item ids], total}
  GET  /api/trade2/fetch/<id,...>?query=<id>     -> {result:[{listing:{price:{amount, currency}}}]}
  GET  /api/trade2/data/static                   -> {result:[{entries:[{id, text}]}]}  id สกุลเงิน -> ชื่อ
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .models import PriceSnapshot
from .normalizer import normalize

TRADE_HOST = "https://www.pathofexile.com"
SEARCH_URL = TRADE_HOST + "/api/trade2/search/poe2/{league}"
FETCH_URL = TRADE_HOST + "/api/trade2/fetch/{ids}?query={query}"
STATIC_URL = TRADE_HOST + "/api/trade2/data/static"

SAMPLE_SIZE = 10           # fetch ได้สูงสุด 10 ชิ้นต่อครั้งอยู่แล้ว
CACHE_SECONDS = 10 * 60
MAX_WAIT_SECONDS = 5.0     # ติด limit นานกว่านี้ -> แจ้งผู้ใช้แทนการค้างรอ


def _user_agent() -> str:
    from . import __version__

    return f"PoePriceCheck/{__version__} (+https://github.com/nokranger/poe-price-check)"


class TradeError(RuntimeError):
    """ถามราคาเทรดไม่สำเร็จ — ข้อความเป็นภาษาไทยพร้อมโชว์ผู้ใช้."""


@dataclass(frozen=True, slots=True)
class TradePrice:
    divine_value: float   # ค่ากลางของ 10 ชิ้นถูกสุด
    low_divine: float     # ชิ้นถูกสุด
    count: int            # จำนวนชิ้นที่ใช้คิด
    total: int            # จำนวนที่ขายอยู่ทั้งหมด (ตามที่ GGG บอก)


# ---- ส่วนบริสุทธิ์ (ทดสอบ offline) ----------------------------------------

def unique_query(name: str, base: str, corrupted: bool) -> dict:
    return {
        "query": {
            "status": {"option": "securable"},
            "name": name,
            "type": base,
            "filters": {"misc_filters": {"filters": {
                "corrupted": {"option": "true" if corrupted else "false"},
            }}},
        },
        "sort": {"price": "asc"},
    }


def currency_names(static_obj: dict) -> dict[str, str]:
    """data/static -> {id สกุลเงินของเว็บเทรด -> ชื่อเต็ม} เช่น "divine" -> "Divine Orb"."""
    names: dict[str, str] = {}
    for group in static_obj.get("result") or []:
        for e in (group or {}).get("entries") or []:
            if isinstance(e, dict) and e.get("id") and e.get("text"):
                names[e["id"]] = e["text"]
    return names


def listing_prices(fetch_obj: dict) -> list[tuple[float, str]]:
    """fetch -> [(จำนวน, id สกุลเงิน)] ข้ามชิ้นที่ไม่ได้ตั้งราคา."""
    out: list[tuple[float, str]] = []
    for r in fetch_obj.get("result") or []:
        price = ((r or {}).get("listing") or {}).get("price") or {}
        amount, currency = price.get("amount"), price.get("currency")
        if isinstance(amount, (int, float)) and amount > 0 and currency:
            out.append((float(amount), str(currency)))
    return out


def summarize(listings: list[tuple[float, str]], names: dict[str, str],
              snapshot: PriceSnapshot, total: int) -> TradePrice | None:
    """แปลงทุกชิ้นเป็น divine ด้วยราคา poe.ninja แล้วหาค่ากลาง. แปลงไม่ได้สักชิ้น -> None."""
    values: list[float] = []
    for amount, currency in listings:
        entry = snapshot.prices.get(normalize(names.get(currency, "")))
        if entry is not None and entry.has_market_data and entry.divine_value > 0:
            values.append(amount * entry.divine_value)
    if not values:
        return None
    values.sort()
    mid = len(values) // 2
    median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
    return TradePrice(median, values[0], len(values), total)


class RateLimiter:
    """จำว่าต้องหยุดถามถึงเมื่อไหร่ จาก header ของ GGG.

    X-Rate-Limit-Rules: "Ip"                 (หรือหลายกฎคั่นด้วย ,)
    X-Rate-Limit-Ip:       "5:10:60,15:60:300"  = max:ช่วงวินาที:โทษวินาที
    X-Rate-Limit-Ip-State: "1:10:0,1:60:0"      = ใช้ไป:ช่วงวินาที:โดนแบนอยู่กี่วินาที
    ใช้ครบโควตาช่วงไหน -> รอจนหมดช่วงนั้น (เผื่อไว้ก่อน ดีกว่าโดนโทษ 60-1800 วินาที).
    """

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self.blocked_until = 0.0

    def remaining(self) -> float:
        return max(0.0, self.blocked_until - self._clock())

    def block(self, seconds: float) -> None:
        self.blocked_until = max(self.blocked_until, self._clock() + max(0.0, seconds))

    def update(self, headers: dict[str, str]) -> None:
        for rule in (headers.get("x-rate-limit-rules") or "").split(","):
            rule = rule.strip().lower()
            if not rule:
                continue
            limits = _triples(headers.get(f"x-rate-limit-{rule}"))
            states = _triples(headers.get(f"x-rate-limit-{rule}-state"))
            for (limit, period, _), (hits, _, restricted) in zip(limits, states):
                if restricted > 0:
                    self.block(restricted)
                elif hits >= limit:
                    self.block(period)


def _triples(value: str | None) -> list[tuple[int, int, int]]:
    out = []
    for part in (value or "").split(","):
        bits = part.strip().split(":")
        if len(bits) == 3 and all(b.isdigit() for b in bits):
            out.append((int(bits[0]), int(bits[1]), int(bits[2])))
    return out


# ---- ส่วนต่อเน็ต -------------------------------------------------------------

def _default_http(method: str, url: str, body: bytes | None, timeout: float):
    """คืน (status, headers ตัวพิมพ์เล็ก, bytes). HTTP error ก็คืน status ไม่ raise."""
    headers = {"User-Agent": _user_agent(), "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, b""


class TradeClient:
    """คุยกับ trade2 API ทีละคำขอ (thread-safe) + limiter แยกตาม policy + cache."""

    def __init__(self, http=None, clock=time.monotonic, sleep=time.sleep, timeout: float = 15.0):
        self._http = http or _default_http
        self._clock = clock
        self._sleep = sleep
        self._timeout = timeout
        self._lock = threading.Lock()
        self._limits = {"search": RateLimiter(clock), "fetch": RateLimiter(clock),
                        "static": RateLimiter(clock)}
        self._names: dict[str, str] | None = None
        self._cache: dict[tuple, tuple[float, TradePrice | None]] = {}

    def price_unique(self, league: str, name: str, base: str, corrupted: bool,
                     snapshot: PriceSnapshot) -> TradePrice | None:
        """ราคาเทรดจริงของยูนีคชิ้นนี้ (None = ไม่มีคนขายแบบซื้อได้ทันที). ผิดพลาด -> TradeError."""
        key = (league, normalize(name), normalize(base), corrupted)
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and self._clock() - hit[0] < CACHE_SECONDS:
                return hit[1]
            names = self._currency_names()
            body = json.dumps(unique_query(name, base, corrupted)).encode("utf-8")
            found = self._call("search", "POST",
                               SEARCH_URL.format(league=urllib.parse.quote(league)), body)
            ids = [i for i in (found.get("result") or []) if isinstance(i, str)][:SAMPLE_SIZE]
            price = None
            if ids:
                fetched = self._call("fetch", "GET", FETCH_URL.format(
                    ids=",".join(ids), query=urllib.parse.quote(str(found.get("id", "")))))
                price = summarize(listing_prices(fetched), names, snapshot,
                                  int(found.get("total") or len(ids)))
            self._cache[key] = (self._clock(), price)
            return price

    def _currency_names(self) -> dict[str, str]:
        if self._names is None:
            self._names = currency_names(self._call("static", "GET", STATIC_URL))
        return self._names

    def _call(self, policy: str, method: str, url: str, body: bytes | None = None) -> dict:
        limiter = self._limits[policy]
        wait = limiter.remaining()
        if wait > MAX_WAIT_SECONDS:
            raise TradeError(f"ถามราคาเทรดถี่ไป — รออีก {wait:.0f} วินาที")
        if wait > 0:
            self._sleep(wait)
        try:
            status, headers, raw = self._http(method, url, body, self._timeout)
        except (OSError, ValueError) as exc:
            raise TradeError(f"ต่อเว็บเทรดไม่ได้: {exc}") from exc
        limiter.update(headers)
        if status == 429:
            retry = headers.get("retry-after", "60")
            limiter.block(float(retry) if retry.isdigit() else 60.0)
            raise TradeError(f"GGG ขอให้พักก่อน — รอ {limiter.remaining():.0f} วินาที")
        if status == 403:
            raise TradeError("GGG ไม่ให้ถาม (HTTP 403) — ลองดูในเว็บเทรดเอง")
        if status != 200:
            raise TradeError(f"เว็บเทรดตอบ HTTP {status}")
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise TradeError("เว็บเทรดตอบกลับผิดรูปแบบ") from exc
        if not isinstance(obj, dict):
            raise TradeError("เว็บเทรดตอบกลับผิดรูปแบบ")
        return obj
