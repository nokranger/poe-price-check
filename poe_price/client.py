"""poe.ninja (PoE2) exchange API client.

ยิงไปที่ exchange/current/overview ทีละ "type" แล้ว parse JSON ออกมาเป็น
dict ของ {key -> PriceEntry}. ใช้ urllib จาก standard library ล้วน ไม่มี dep.

รูปร่าง response (exchange/current/overview):
  items[]      -> { id, name }            ใช้ map id -> ชื่อแสดงผล
  lines[]      -> { id, primaryValue }    ราคาในสกุล primary ของลีก
  core.primary -> "divine" | "exalted"    primaryValue คิดเป็นสกุลไหน
  core.rates   -> { exalted, divine, ... } กี่หน่วยของสกุลนั้น = 1 primary

ยูนีคใช้ stash/current/item/overview: ไม่มี items[], ชื่ออยู่ใน lines[].name
(+ listingCount, corrupted) ส่วน core เหมือนกัน — ดู parse_item_response.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

from .leagues import LeagueIndex, parse_index_state
from .models import PriceEntry
from .normalizer import normalize

BASE_URL = "https://poe.ninja/poe2/api/economy/exchange/current/overview"
# รายชื่อลีกทั้งหมด (host เดียวกับราคา — poe.ninja เท่านั้น ตาม SECURITY.md)
LEAGUES_URL = "https://poe.ninja/poe2/api/data/index-state"

# หมวด "GENERAL" ของ poe.ninja ที่ยิง exchange API ได้จริง (ยืนยันครบ 15 หมวดกับลีก
# Conquerors of Wraeclast). รายชื่อหมวดไม่มี API ให้ดึง (ฝังอยู่ใน JS ของหน้าเว็บ) —
# เช็คหมวดใหม่ได้จาก sidebar หมวด General ที่ poe.ninja/poe2/economy. ชื่อไอเทมในแต่ละหมวดมาจาก API ทุกรอบ — ไอเทมใหม่ในหมวดเดิม
# ตีราคาได้เองโดยไม่ต้องแก้โค้ด; ต้องแก้ตรงนี้เฉพาะตอน poe.ninja เพิ่ม "หมวดใหม่".
# ครอบคลุมของที่โผล่ในเกือบทุก panel รวม alloy (อยู่ในหมวด Verisium). ต้นฉบับใช้แค่ 5
# หมวด (Currency/Runes/Expedition/Verisium/UncutGems) เพราะทำเฉพาะ panel Verisium Remnant —
# เราดึงกว้างกว่าเพื่อตีราคาของทั่วไปได้. ปรับชุดได้ผ่าน PriceRepository(types=...).
# ชื่อ type ภายในของ poe.ninja ไม่ตรงกับ slug บน URL เสมอไป — ที่ต่าง:
#   slug omens          -> type "Ritual"    (omen ได้จาก Ritual)
#   slug abyssal-bones  -> type "Abyss"
#   slug breach-catalyst-> type "Breach"
#   slug liquid-emotions-> type "Delirium"
#   slug forgemarks-and-bloodmarks -> type "Forgemarks" (ของลีก Conquerors: Sanguar/Iron/Hide/Gold/Bloodvial)
# (ที่เหลือ slug = PascalCase ของ slug ตรง ๆ). ทุก type ใช้ exchange endpoint + โครงสร้าง JSON เดียวกัน.
EXCHANGE_TYPES: tuple[str, ...] = (
    "Currency", "Fragments", "UncutGems", "LineageSupportGems", "Essences",
    "SoulCores", "Idols", "Runes", "Expedition", "Verisium",
    "Ritual", "Abyss", "Breach", "Delirium", "Forgemarks",
)

# ยูนีค + แท็บเล็ต — อยู่คนละ endpoint ("stash item overview") และ JSON คนละรูป (ชื่ออยู่ใน
# line ตรง ๆ ไม่มี items[] ให้ map id). ราคา = ราคาที่ poe.ninja โชว์ (ไม่ดู roll/corrupt ของชิ้นจริง)
# ชื่อซ้ำ (เช่น ฐานปกติ vs Runemastered, corrupted) เลือกตัวที่ขายกันเยอะสุด.
#   slug unique-relics -> type "UniqueSanctumRelics" (ที่เหลือ PascalCase ของ slug)
ITEM_BASE_URL = "https://poe.ninja/poe2/api/economy/stash/current/item/overview"
UNIQUE_TYPES: tuple[str, ...] = (
    "UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks",
    "UniqueCharms", "UniqueJewels", "UniqueSanctumRelics", "UniqueTablets",
)
# ไม่ดึง PrecursorTablets: เป็นแท็บเล็ตธรรมดา (~1c) ชื่อเป็นแค่ฐาน ("Expedition Tablet")
# ทำให้ป้ายเมนู "Expedition" ไป prefix-match ได้ราคาผิด ๆ และตัว magic/rare ในเกมมีชื่อ affix อยู่ดี.

# ทุกหมวดที่ดึง. ลำดับสำคัญ: ชื่อซ้ำข้ามหมวด หมวดที่มาก่อนชนะ (exchange ก่อนยูนีค).
ALL_TYPES: tuple[str, ...] = EXCHANGE_TYPES + UNIQUE_TYPES

# poe.ninja กรอง bot ด้วย User-Agent/Referer — เลียนแบบ browser ปกติ.
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)


class PriceFetchError(RuntimeError):
    """ดึงราคาของ type หนึ่งไม่สำเร็จ (HTTP error / network / JSON เพี้ยน)."""


def build_request(league: str, exchange_type: str) -> urllib.request.Request:
    slug = league.replace(" ", "").lower()
    type_slug = exchange_type.lower()
    query = urllib.parse.urlencode({"league": league, "type": exchange_type})
    base = ITEM_BASE_URL if exchange_type in UNIQUE_TYPES else BASE_URL
    url = f"{base}?{query}"
    headers = {
        "User-Agent": _USER_AGENT,
        "Referer": f"https://poe.ninja/poe2/economy/{slug}/{type_slug}",
        "Accept": "application/json",
    }
    return urllib.request.Request(url, headers=headers)


def fetch_type(league: str, exchange_type: str, timeout: float = 30.0) -> dict[str, PriceEntry]:
    """ดึงและ parse ราคา 1 หมวด. ถ้า fail จะ raise PriceFetchError."""
    req = build_request(league, exchange_type)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise PriceFetchError(f"{exchange_type}: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise PriceFetchError(f"{exchange_type}: {exc}") from exc
    if exchange_type in UNIQUE_TYPES:
        return parse_item_response(raw)
    return parse_response(raw)


def fetch_league_index(timeout: float = 10.0) -> LeagueIndex:
    """ดึงรายชื่อลีก (เล่นอยู่ + จบแล้ว) จาก poe.ninja. ทุกความผิดพลาด -> PriceFetchError.

    ต้องห่อทุกแบบ (เน็ตหลุดกลางทาง, ได้หน้า HTML แทน JSON ฯลฯ) ไม่ใช่แค่ HTTP/URL error —
    ผู้เรียกรันบน background thread ตอนเปิดโปรแกรม ถ้ามี exception หลุดไป thread จะตาย
    แล้วสถานะบนจอค้างที่ "กำลังดึงราคาครั้งแรก…" ตลอด (บั๊กของ v0.1.8).
    """
    headers = {
        "User-Agent": _USER_AGENT,
        "Referer": "https://poe.ninja/poe2/economy",
        "Accept": "application/json",
    }
    req = urllib.request.Request(LEAGUES_URL, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
        return parse_index_state(raw)
    except urllib.error.HTTPError as exc:
        raise PriceFetchError(f"leagues: HTTP {exc.code}") from exc
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise PriceFetchError(f"leagues: {exc!r}") from exc


def parse_response(raw: str) -> dict[str, PriceEntry]:
    """แปลง JSON string -> {key -> PriceEntry}. แยกออกมาเป็นฟังก์ชันบริสุทธิ์
    เพื่อทดสอบได้แบบ offline โดยไม่ต้องยิงเน็ต."""
    result: dict[str, PriceEntry] = {}
    obj = json.loads(raw)

    # id -> ชื่อแสดงผล
    name_map: dict[str, str] = {}
    icons: dict[str, str | None] = {}
    for item in obj.get("items") or []:
        item_id = item.get("id")
        name = item.get("name")
        if item_id is not None and name is not None:
            name_map[item_id] = name
            icons[item_id] = item.get("image")

    to_entry = _entry_converter(obj.get("core") or {})
    for line in obj.get("lines") or []:
        line_id = line.get("id")
        if line_id is None or line_id not in name_map:
            continue
        key = normalize(name_map[line_id])
        if not key:
            continue
        result[key] = to_entry(line.get("primaryValue"), icons[line_id])

    return result


def parse_item_response(raw: str) -> dict[str, PriceEntry]:
    """แปลง JSON ของ stash item overview (ยูนีค/แท็บเล็ต) -> {key -> PriceEntry}.

    ชื่อเดียวกันมีได้หลายบรรทัด (ฐานต่าง / Runemastered / corrupted / Normal-Magic-Rare)
    แต่ OCR อ่านได้แค่ชื่อ — เลือกบรรทัดที่น่าจะเป็นชิ้นที่ผู้เล่นถืออยู่ที่สุด:
    ไม่ corrupted ก่อน, มีราคาก่อน, แล้วขายกันเยอะสุด (listingCount).
    """
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("item overview ไม่ใช่ JSON object")
    to_entry = _entry_converter(obj.get("core") or {})

    best: dict[str, tuple[tuple, object, str | None]] = {}
    for line in obj.get("lines") or []:
        if not isinstance(line, dict):
            continue
        key = normalize(line.get("name") or "")
        if not key:
            continue
        value = line.get("primaryValue")
        rank = (
            not line.get("corrupted", False),
            value is not None,
            line.get("listingCount") or 0,
        )
        # ราคาตามชื่ออย่างเดียว (OCR) + ราคาแยกตามฐาน (Ctrl+C รู้ฐาน) — เลือกแบบเดียวกัน
        keys = [key]
        base = normalize(line.get("baseType") or "")
        if base:
            keys.append(variant_key(key, base))
        for k in keys:
            if k not in best or rank > best[k][0]:
                best[k] = (rank, value, line.get("icon"))

    return {key: to_entry(value, icon) for key, (_, value, icon) in best.items()}


# ตัวคั่นของ key ราคาแยกตามฐาน ("ชื่อ|ฐาน"). normalize() ลบ "|" ทิ้งเสมอ จึงไม่มีทาง
# ชนกับ key ปกติ/ชื่อจาก OCR — repository แยก key พวกนี้ไปเก็บใน snapshot.variants
VARIANT_SEP = "|"


def variant_key(name: str, base: str) -> str:
    """key ราคายูนีคแยกตามฐาน (normalize ให้เอง)."""
    return f"{normalize(name)}{VARIANT_SEP}{normalize(base)}"


def _entry_converter(core: dict):
    """คืนฟังก์ชัน primaryValue -> PriceEntry ตามอัตราใน core ของ response นั้น.

    rates[x] = กี่ x เท่ากับ 1 หน่วยของ primary. ถ้า primary คือ divine/exalted เอง
    rate ของมันคือ 1 โดยปริยาย (และมักไม่อยู่ใน rates).
    primaryValue = None -> poe.ninja รู้จักไอเทมแต่ยังไม่มีข้อมูลซื้อขาย (mark ไว้ ไม่ทิ้ง).
    """
    primary = core.get("primary") or "divine"
    rates = core.get("rates") or {}
    divine_per_primary = 1.0 if primary == "divine" else float(rates.get("divine") or 0.0)
    exalted_per_primary = 1.0 if primary == "exalted" else float(rates.get("exalted") or 1.0)
    chaos_per_primary = 1.0 if primary == "chaos" else float(rates.get("chaos") or 0.0)

    def to_entry(primary_value, icon: str | None = None) -> PriceEntry:
        if primary_value is None:
            return PriceEntry(0.0, 0.0, has_market_data=False, icon=icon)
        primary_value = float(primary_value)
        return PriceEntry(
            primary_value * divine_per_primary,
            round(primary_value * exalted_per_primary, 1),
            round(primary_value * chaos_per_primary, 1),
            icon=icon,
        )

    return to_entry
