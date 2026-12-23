"""poe_price — PoE2 price helper core.

ดึงราคา currency / uncut gems จาก poe.ninja (PoE2) มาเก็บไว้ในหน่วยความจำ
พร้อม cache + auto-refresh ทุก 5-10 นาที (ตั้งได้). ออกแบบให้เป็น data core ที่ทดสอบแยกได้
โดยไม่ผูกกับ GUI/overlay (จะมาต่อยอดทีหลัง).

ไม่มี dependency ภายนอก — ใช้ standard library ของ Python ล้วน.
"""

__version__ = "0.1.13"  # ต้องอยู่ก่อน import ข้างล่าง (client.py ใช้ทำ User-Agent)

from .matcher import MatchResult, resolve
from .models import PriceEntry, PriceSnapshot
from .normalizer import normalize
from .repository import PriceRepository

__all__ = [
    "PriceEntry",
    "PriceSnapshot",
    "PriceRepository",
    "MatchResult",
    "resolve",
    "normalize",
]
