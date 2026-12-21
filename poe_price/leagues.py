"""รายชื่อลีกจาก poe.ninja + ตัดสินใจย้ายลีกอัตโนมัติเมื่อลีกที่ตั้งไว้จบแล้ว.

poe.ninja (poe2/api/data/index-state) แบ่งลีกเป็น 2 กอง:
  economyLeagues    -> ลีกที่ยังเล่นอยู่ (ลีกใหม่สุดมาก่อน แล้วตามด้วยลีกถาวร Standard/Hardcore)
  oldEconomyLeagues -> ลีกที่จบไปแล้ว (ราคาค้าง ไม่อัปเดตแล้ว)

กติกาย้ายลีก: ถ้าลีกที่ผู้ใช้ตั้งไว้ไปอยู่ในกอง "จบแล้ว" -> ย้ายไปลีกปัจจุบันตัวแรก
ที่เป็นประเภทเดียวกัน (softcore -> softcore, HC -> HC). ลีกที่ยังเล่นอยู่ ลีกถาวร
และชื่อที่ผู้ใช้พิมพ์เอง (ไม่อยู่ในกองไหนเลย) จะไม่ถูกแตะ.

ช่วงที่ประกาศลีกใหม่แล้วแต่ลีกเก่ายังไม่จบ ลีกเก่ายังอยู่ในกอง "เล่นอยู่" จึงไม่ย้าย —
ผู้ใช้ได้ราคาลีกเก่าที่ยังขยับอยู่ จนกว่า poe.ninja จะย้ายมันไปกอง "จบแล้ว" เอง.

ฟังก์ชันบริสุทธิ์ทั้งหมด (ไม่ต่อเน็ต) — ส่วนดึงจริงอยู่ที่ client.fetch_league_index().
"""

from __future__ import annotations

import json
from dataclasses import dataclass

# ใช้เฉพาะตอนยังไม่มี config / ต่อ poe.ninja ไม่ได้. ลีกจบเมื่อไหร่ โปรแกรมย้ายให้เอง
# จึงไม่จำเป็นต้องออกเวอร์ชันใหม่แค่เพื่อเปลี่ยนค่านี้
DEFAULT_LEAGUE = "Conquerors of Wraeclast"


@dataclass(frozen=True)
class League:
    name: str
    hardcore: bool


@dataclass(frozen=True)
class LeagueIndex:
    current: tuple[League, ...]
    ended: tuple[League, ...]

    @property
    def names(self) -> list[str]:
        """ชื่อลีกที่ยังเล่นอยู่ ตามลำดับของ poe.ninja (ใช้เติมดรอปดาวน์)."""
        return [league.name for league in self.current]

    def successor(self, league: str) -> str | None:
        """ถ้า league จบแล้ว คืนชื่อลีกปัจจุบันประเภทเดียวกัน; ไม่ต้องย้าย -> None."""
        key = league.strip().casefold()
        if any(lg.name.casefold() == key for lg in self.current):
            return None
        ended = next((lg for lg in self.ended if lg.name.casefold() == key), None)
        if ended is None:
            return None
        return next((lg.name for lg in self.current if lg.hardcore == ended.hardcore), None)


def _is_hardcore(entry: dict, name: str) -> bool:
    flag = entry.get("hardcore")
    if isinstance(flag, bool):
        return flag
    lowered = name.casefold()
    return lowered.startswith("hc ") or "hardcore" in lowered


def _parse_group(entries) -> tuple[League, ...]:
    leagues: list[League] = []
    seen: set[str] = set()
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        if not isinstance(name, str) or not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        leagues.append(League(name, _is_hardcore(entry, name)))
    return tuple(leagues)


def parse_index_state(raw: str) -> LeagueIndex:
    """แปลง JSON ของ index-state -> LeagueIndex. raise ValueError ถ้าไม่ใช่ JSON object."""
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("index-state: expected a JSON object")
    return LeagueIndex(
        current=_parse_group(obj.get("economyLeagues")),
        ended=_parse_group(obj.get("oldEconomyLeagues")),
    )
