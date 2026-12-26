"""สร้าง poe_price/thai_names.py ใหม่ — รันเองตอนพัฒนา เมื่อเกมมีไอเทมใหม่ (โปรแกรมหลักไม่เรียกไฟล์นี้).

    py tools/update_thai_names.py

จับคู่ชื่อไทยกับชื่ออังกฤษด้วยรหัสไอเทมจาก trade API ของ GGG (www = อังกฤษ, th = ไทย) สองคำขอ.
"""

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from poe_price.client import USER_AGENT  # noqa: E402

_LEVEL_EN = re.compile(r"\s*\(Level \d+\)$")
_LEVEL_TH = re.compile(r"\s*\(เลเวล \d+\)$")


def fetch(host: str) -> dict[str, str]:
    req = urllib.request.Request(f"https://{host}/api/trade2/data/static", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        groups = json.load(resp)["result"]
    return {e["id"]: " ".join(e["text"].split()) for g in groups for e in g["entries"]
            if e["id"] != "sep" and e.get("text")}


def main() -> None:
    english = fetch("www.pathofexile.com")
    time.sleep(2)
    thai = fetch("th.pathofexile.com")
    names: dict[str, set[str]] = {}
    for item_id, th in thai.items():
        en = english.get(item_id)
        if en is None or th == en:
            continue
        names.setdefault(th, set()).add(en)
        # เจมหยาบ: ในเกมเลเวลอยู่คนละบรรทัดกับชื่อ จึงต้องมีชื่อที่ไม่มีเลเวลด้วย
        if _LEVEL_TH.search(th) and _LEVEL_EN.search(en):
            names.setdefault(_LEVEL_TH.sub("", th), set()).add(_LEVEL_EN.sub("", en))
    clashes = {th: en for th, en in names.items() if len(en) > 1}  # แปลซ้ำกัน = เดาไม่ได้ ไม่ใส่
    table = {th: en.pop() for th, en in sorted(names.items()) if th not in clashes}

    lines = ['"""ชื่อไอเทมในเกมภาษาไทย -> ชื่ออังกฤษที่ poe.ninja ใช้.', "",
             "ไฟล์นี้สร้างจาก tools/update_thai_names.py — อย่าแก้มือ.", '"""', "", "THAI_TO_ENGLISH = {"]
    lines += [f"    {json.dumps(th, ensure_ascii=False)}: {json.dumps(en, ensure_ascii=False)}," for th, en in table.items()]
    lines += ["}", ""]
    (ROOT / "poe_price" / "thai_names.py").write_text("\n".join(lines), encoding="utf-8")
    print(f"english {len(english)}, thai {len(thai)}, written {len(table)}, ambiguous {len(clashes)}")
    print(ascii(clashes))


if __name__ == "__main__":
    main()
