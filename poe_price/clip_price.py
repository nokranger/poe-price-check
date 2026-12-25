"""ตีราคาไอเทมจากข้อความ Ctrl+C (ParsedItem) ด้วยราคา poe.ninja ใน snapshot.

ฟังก์ชันบริสุทธิ์ (ไม่แตะเน็ต/หน้าจอ) — ทดสอบ offline ได้.
ข้อความจากเกมเป็นชื่อเป๊ะ จึงจับคู่แบบ exact (+ เจมแบบปักเลเวล) เท่านั้น ไม่ใช้ fuzzy
(fuzzy มีไว้ทนชื่อเพี้ยนจาก OCR — ที่นี่ไม่มีอะไรเพี้ยน ใช้แล้วมีแต่เสี่ยงได้ราคาผิดชิ้น).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .client import variant_key
from .item_text import ParsedItem
from .matcher import resolve
from .models import PriceEntry, PriceSnapshot
from .normalizer import normalize


@dataclass(frozen=True, slots=True)
class ClipQuote:
    """ผลตีราคาไอเทมที่ก๊อปมา.

    - title:   ข้อความหัวป้าย (เช่น "Mageblood" / "20x Divine Orb")
    - entry:   ราคาต่อชิ้นจาก poe.ninja (None = ไม่มีราคา -> ดู note)
    - quantity: จำนวนกอง
    - note:    ข้อความแทนราคาเมื่อตีราคาไม่ได้ (None = มีราคา)
    - trade:   ถามราคาเทรดจริงของ GGG ได้ไหม (เฉพาะยูนีคที่ identify แล้ว)
    """

    title: str
    entry: PriceEntry | None
    quantity: int = 1
    note: str | None = None
    trade: bool = False

    def total(self, unit: str) -> float | None:
        if self.entry is None or not self.entry.has_market_data:
            return None
        return entry_value(self.entry, unit) * self.quantity


def entry_value(entry: PriceEntry, unit: str) -> float:
    """ราคาต่อชิ้นตามหน่วย 'divine' | 'exalted' | 'chaos'."""
    if unit == "exalted":
        return entry.exalted_value
    if unit == "chaos":
        return entry.chaos_value
    return entry.divine_value


def fmt_price(value: float) -> str:
    """ตัวเลขราคาบนป้าย: 4 หลักสำคัญ (0.0031 / 25.3), ค่ามากใส่คอมมา (134,054),
    ไม่มีเลขแบบ 1e+05 / 6.7e-05 ที่คนอ่านไม่ออก. ปัดแค่ตอนโชว์ — ตัวราคาเก็บละเอียดไว้คูณจำนวน."""
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    return f"{Decimal(f'{value:.4g}'):f}"


def divine_to(unit: str, divine: float, snapshot: PriceSnapshot) -> float:
    """แปลงมูลค่าหน่วย divine เป็นหน่วยที่ผู้ใช้เลือก ด้วยอัตราของ Divine Orb ใน snapshot."""
    if unit == "divine":
        return divine
    rate = snapshot.prices.get("divine orb")
    if rate is None:
        return divine
    return divine * (rate.exalted_value if unit == "exalted" else rate.chaos_value)


def quote_item(snapshot: PriceSnapshot, item: ParsedItem) -> ClipQuote:
    rarity = item.rarity

    if item.unidentified:
        return ClipQuote(item.base_type, None, note="ยังไม่ identify — ตีราคาไม่ได้")

    if rarity == "Unique":
        # รู้ฐาน -> ใช้ราคาของฐานนั้นก่อน (เช่น Runemastered แพงกว่าฐานปกติหลายเท่า)
        entry = snapshot.variants.get(variant_key(item.name, item.base_type))
        if entry is None:
            entry = snapshot.prices.get(normalize(item.name))
        note = None if entry is not None else "ไม่มีราคาใน poe.ninja"
        title = f"{item.name} (corrupted)" if item.corrupted else item.name
        return ClipQuote(title, entry, note=note, trade=True)

    if rarity in ("Rare", "Magic"):
        return ClipQuote(item.name, None, note="ของ rare/magic ตีราคาตาม mod ไม่ได้")

    # currency / normal / gem — ชื่อบรรทัดเดียว. เจมเติมเลเวลให้ตรง key ของ poe.ninja
    lookup = item.name
    if item.gem_level is not None and "level" not in lookup.lower():
        lookup = f"{lookup} Level {item.gem_level}"
    result = resolve(snapshot, lookup)
    entry = result.entry if result.method in ("exact", "gem") else None
    title = f"{item.stack}x {item.name}" if item.stack > 1 else item.name
    note = None if entry is not None else "ไม่มีราคาใน poe.ninja"
    return ClipQuote(title, entry, quantity=item.stack, note=note)
