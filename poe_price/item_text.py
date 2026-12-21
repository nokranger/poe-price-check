"""แยกข้อความไอเทมที่ "เกม" คัดลอกให้ตอนผู้เล่นกด Ctrl+C บนไอเทม (ฟีเจอร์ของเกมเอง).

โปรแกรมแค่อ่านข้อความนี้จาก clipboard — ไม่ส่งปุ่ม/ไม่จำลอง Ctrl+C เข้าเกม.
ได้ชื่อ + ฐาน + rarity + จำนวนกอง แบบเป๊ะ (ไม่ต้องเดาจาก OCR) จึงตีราคายูนีคตามฐานได้ถูก.

รูปแบบ (แต่ละส่วนคั่นด้วย "--------"):

    Item Class: Belts
    Rarity: Unique
    Mageblood            <- ชื่อ (unique/rare ที่ identify แล้ว)
    Utility Belt         <- ฐาน
    --------
    Requires: Level 55
    --------
    ...
    --------
    Corrupted

currency / normal / gem มีบรรทัดชื่อบรรทัดเดียว (= ฐาน). magic มีชื่อเต็มรวม affix บรรทัดเดียว.
ยูนีค/แรร์ที่ยังไม่ identify มีแค่ฐาน + บรรทัด "Unidentified".
แนวคิดอ้างอิงจาก fork Icevasin/poe-price-check (MIT) แต่เขียนใหม่ให้เหลือเท่าที่ใช้.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SEPARATOR = "--------"

_STACK = re.compile(r"^Stack Size:\s*([\d,.\s]+)/")
_GEM_LEVEL = re.compile(r"^Level:\s*(\d+)")


@dataclass(frozen=True, slots=True)
class ParsedItem:
    item_class: str
    rarity: str        # Normal | Magic | Rare | Unique | Currency | Gem | ...
    name: str          # ชื่อที่โชว์ (unique/rare = ชื่อเฉพาะ, อื่น ๆ = บรรทัดชื่อบรรทัดเดียว)
    base_type: str     # ฐาน (ถ้ามีบรรทัดเดียว = เท่ากับ name)
    stack: int = 1
    gem_level: int | None = None
    corrupted: bool = False
    unidentified: bool = False


def looks_like_item(text: str) -> bool:
    """เช็คถูก ๆ ว่าข้อความใน clipboard น่าจะเป็นไอเทมจากเกม (กันอ่านของอื่นที่ผู้ใช้ก๊อป)."""
    return text.lstrip().startswith("Item Class:")


def _sections(text: str) -> list[list[str]]:
    sections: list[list[str]] = [[]]
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if line == SEPARATOR:
            sections.append([])
        elif line:
            sections[-1].append(line)
    return [s for s in sections if s]


def parse_item_text(text: str) -> ParsedItem | None:
    """ข้อความ Ctrl+C -> ParsedItem. ไม่ใช่ไอเทม/รูปแบบไม่รู้จัก -> None."""
    if not looks_like_item(text):
        return None
    sections = _sections(text)
    item_class = rarity = ""
    names: list[str] = []
    for i, line in enumerate(sections[0]):
        if line.startswith("Item Class:"):
            item_class = line.split(":", 1)[1].strip()
        elif line.startswith("Rarity:"):
            rarity = line.split(":", 1)[1].strip()
            names = sections[0][i + 1:]
            break
    if not rarity or not names:
        return None
    name = names[0]
    base = names[1] if len(names) >= 2 else names[0]

    stack = 1
    gem_level = None
    corrupted = unidentified = False
    is_gem = rarity == "Gem" or "gem" in item_class.lower()
    for section in sections[1:]:
        # ส่วน "Requires"/"Requirements" มี "Level: N" ที่เป็นเลเวลตัวละคร ไม่ใช่เลเวลเจม
        if section[0].startswith(("Requires", "Requirements")):
            continue
        for line in section:
            if line == "Corrupted":
                corrupted = True
            elif line == "Unidentified":
                unidentified = True
            elif (m := _STACK.match(line)):
                digits = re.sub(r"[^\d]", "", m.group(1))
                stack = max(1, int(digits)) if digits else 1
            elif is_gem and gem_level is None and (m := _GEM_LEVEL.match(line)):
                gem_level = int(m.group(1))

    return ParsedItem(item_class=item_class, rarity=rarity, name=name, base_type=base,
                      stack=stack, gem_level=gem_level, corrupted=corrupted,
                      unidentified=unidentified)
