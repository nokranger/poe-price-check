# PoE Price Check

ตัวช่วยเช็คราคา currency / รางวัล / alloy ของ **Path of Exile 2** — อ่านรายการของบนหน้าจอ
ด้วย OCR แล้วโชว์ราคาจาก poe.ninja ทับไว้ข้าง ๆ ของแต่ละชิ้น

- **price core** (ดึงราคา + fuzzy match): ไม่มี dependency เลย ใช้ stdlib ล้วน
- **OCR** (อ่านหน้าจอ): จับภาพด้วย ctypes + ใช้ **Windows OCR ในตัว Windows** (ไม่ต้องลง engine แยก)
- **overlay**: tkinter + ctypes — โปร่งแสง คลิกทะลุ มี hotkey + หน้า Settings

> 🔒 ปลอดภัยทั้งต่อเครื่องและต่อบัญชีเกม — อ่าน [SECURITY.md](SECURITY.md)
> (อ่านหน้าจออย่างเดียว ไม่ยุ่งกับหน่วยความจำ/ไฟล์/เครือข่ายของเกม)

[![Support on YouTube](https://img.shields.io/badge/❤_Support-Join_Nokranger_on_YouTube-red?logo=youtube&logoColor=white)](https://www.youtube.com/c/NokrangerChannel/join)

ของฟรี 100% — ถ้าชอบและอยากสนับสนุนการพัฒนา **สมัครสมาชิกช่อง [Nokranger บน YouTube](https://www.youtube.com/c/NokrangerChannel/join)** ได้ (ไม่บังคับ ทุกฟีเจอร์ใช้ได้ฟรีเสมอ) 🙏

---

## ภาพตัวอย่าง (Screenshots)

ราคาโผล่ข้างของแต่ละชิ้น — กด **F6** สลับหน่วยเงินได้สด ๆ:

| divine | exalted | chaos |
|:---:|:---:|:---:|
| ![divine](docs/divine.png) | ![exalted](docs/exalt.png) | ![chaos](docs/chaos.png) |

ใช้ได้กับหลาย panel — Runeshape Combinations, ช่องเก็บของ, Currency Exchange ฯลฯ
(ขอแค่ OCR อ่านชื่อไอเทมออก + ไอเทมอยู่ในหมวดที่ดึง ก็ตีราคาได้):

| Expedition | ช่องเก็บของ | Currency Exchange |
|:---:|:---:|:---:|
| ![expedition](docs/expedition.png) | ![bag](docs/bag.png) | ![exchange](docs/exchange.png) |

หน้าตั้งค่า (กด F8) — เลือกลีก / หน่วยเงิน / ปุ่มลัด / ความทึบ / ขนาดตัวหนังสือ / ปิดโปรแกรม:

![settings](docs/setting.png)

**ใหม่ (v0.1.6) — เช็คข่าวลือ Expedition (Island Rumours):** เอาเมาส์ชี้ **Expedition Logbook**
ให้ข่าวลือโชว์ → กด **F9** → ตารางบอกว่าแต่ละข่าวลือไป **แมพไหน / มอดเด่นอะไร / เทียร์ความคุ้ม**
(สีตามเทียร์ S–F) รองรับครบทั้ง 19 ข่าวลือ:

![expedition rumours](docs/rumours.png)

---

# วิธีใช้งาน — เลือกได้ 2 แบบ

> ⚠️ **ก่อนใช้ทุกแบบ:** ตั้งเกมเป็นโหมด **Windowed** หรือ **Borderless** (ห้าม Exclusive Fullscreen)
> ไม่งั้นจับภาพหน้าจอไม่ได้ (ได้จอดำ) และ overlay จะไม่ขึ้น

### ⚡ วิธีใช้แบบเร็ว (4 ขั้นตอน)
1. ตั้งเกมเป็น **Windowed / Borderless**
2. เปิดโปรแกรม รอมุมซ้ายบนขึ้น **"พร้อม! ได้ราคา…"**
3. ในเกมเปิดหน้าต่างของ / ค่าเงิน / รางวัล
4. กด **F9** → ราคาโผล่ข้างของ (กดอีกครั้ง = ซ่อน) · **F6** สลับหน่วยเงิน · **F8** ตั้งค่า

> 💡 ในโปรแกรมมีปุ่ม **"📖 วิธีใช้งาน"** (กด F8 → ปุ่มบนสุด) อธิบายเป็นภาษาไทยให้ในตัว

## แบบที่ 1 — ไฟล์ .exe (ง่ายสุด สำหรับผู้ใช้ทั่วไป)

เหมาะกับคนที่อยากใช้เลย ไม่ต้องลงอะไร

1. โหลด **zip** จากหน้า [Releases](https://github.com/nokranger/poe-price-check/releases/latest) → แตก zip → เปิด `PoE Price Check.exe` ข้างใน
   - ไฟล์ใน Releases **build อัตโนมัติบน GitHub Actions จากซอร์สโค้ดตรง ๆ** (ไม่ได้ build บนเครื่องส่วนตัว)
     พร้อม attestation พิสูจน์ได้ว่าตรงกับซอร์ส: `gh attestation verify <ไฟล์ zip> --repo nokranger/poe-price-check`
2. **ดับเบิลคลิก** เปิดได้เลย — ไม่ต้องลง Python, ไม่มีหน้าต่าง cmd
   - ครั้งแรก Windows SmartScreen อาจเตือน "Unknown publisher" → กด **More info → Run anyway**
   - แอนตี้ไวรัสบางตัวอาจเตือน (false positive ของไฟล์ PyInstaller ที่ไม่ได้เซ็น) → อนุญาตได้
3. เข้าเกม เปิดหน้าต่างของ/ค่าเงิน แล้วกด **F9** ราคาจะโผล่ข้างของแต่ละชิ้น

## แบบที่ 2 — รันจาก source (สำหรับสายเทค / อยากตรวจสอบโค้ดเอง)

เหมาะกับคนที่อยากอ่าน/แก้โค้ด หรือไม่อยากเชื่อใจไฟล์ .exe ของคนอื่น

**สิ่งที่ต้องมี:** Windows 10/11 + Python 3.13

```bash
# 1. โหลดโค้ด (git clone หรือ Download ZIP จาก GitHub)
git clone <repo-url>
cd POE

# 2. ติดตั้ง dependency (winrt สำหรับ OCR — price core เฉย ๆ ไม่ต้องลงอะไร)
py -m pip install -r requirements.txt

# 3. เปิดโปรแกรมเต็ม (overlay)
py run.py
```

รันจาก source ได้ **เครื่องมือ terminal เพิ่ม** ที่ exe ไม่มี:

```bash
# เช็คราคาในเทอร์มินัลล้วน (ไม่ต้องเปิด overlay)
py -m poe_price "Conquerors of Wraeclast" -s "Divine Orb"
py -m poe_price "Conquerors of Wraeclast" --top 20          # โชว์ 20 อันดับแพงสุด

# จับภาพหน้าจอ -> อ่านราคา แสดงใน terminal
py -m poe_price.scan "Conquerors of Wraeclast"

# ทดสอบว่า OCR ใช้ได้
py run.py --selftest        # ต้องขึ้น "SELFTEST OK"
```

### build เป็น .exe เอง (จาก source)

อยากได้ .exe ไว้ใช้/แจกเอง — **ดับเบิลคลิก [`build.bat`](build.bat)** (หรือคำสั่งข้างล่าง)
ได้ไฟล์ `dist\PoE Price Check.exe`

```bash
py -m pip install -r requirements-build.txt
py -m PyInstaller --onefile --windowed --name "PoE Price Check" ^
  --add-data "img;img" --collect-all winrt --collect-submodules poe_price run.py
```

- `--windowed` = ไม่มีหน้าต่าง cmd (log ไปที่ `%LOCALAPPDATA%\PoePriceHelper\log.txt`)
- `--collect-all winrt` = ฝัง Windows OCR binding (จำเป็น ไม่งั้น OCR พังในไฟล์ .exe)
- build จาก `run.py` (ไม่ใช่ `poe_price/app.py` ตรง ๆ — ไม่งั้น relative import พัง)

**โดน antivirus เตือน?** เป็น false positive ของ PyInstaller (ไฟล์ใหม่ + ไม่ได้เซ็น) ลดได้โดย
ใช้ **[`build-onedir.bat`](build-onedir.bat)** แทน — build แบบ `--onedir` แล้ว zip (`dist\PoE-Price-Check.zip`)
โดนแฟลกน้อยกว่า `--onefile` มาก (เพราะไม่แตกไฟล์ลง temp ตอนรัน) + สร้าง SHA256 ให้ผู้ใช้ตรวจสอบด้วย.
แก้เพิ่ม: รายงาน false positive ที่ microsoft.com/wdsi/filesubmission, หรือเซ็นโค้ดฟรีผ่าน SignPath (OSS)

---

# ปุ่มลัด & การตั้งค่า

| ปุ่ม | ทำอะไร |
|------|--------|
| **F9** | แสดง/ซ่อนราคา (อ่านครั้งเดียว ค้างไว้ ไม่กะพริบ — เลื่อน/เปลี่ยนของแล้วกด F9 ใหม่) |
| **Ctrl+C** (ปุ่มของเกม) | ชี้ไอเทมแล้วกด Ctrl+C → ราคาของชิ้นนั้นขึ้นข้างเมาส์ (ดู "โหมด Ctrl+C" ข้างล่าง) |
| **F7** | จำรูปไอเทมในช่อง (Ritual / กระเป๋า / stash) → ราคาขึ้นในแต่ละช่อง (ดู "โหมดจำรูป" ข้างล่าง) |
| **F6** | สลับหน่วยเงิน: divine → exalted → chaos |
| **F8** | เปิดหน้า **ตั้งค่า** (ลีก / หน่วยเงิน / ปุ่มลัด / ความทึบ / ขนาดตัวหนังสือ / ดึงราคาใหม่) |
| **Ctrl+Alt+Q** | ออก |

> ราคาจาก F9/F7 **หายเองใน 30 วินาที** (กดปุ่มเดิมซ้ำ = ซ่อนทันที) — ปรับเป็น 10/20/60 วินาที หรือไม่หายเองได้ใน F8
>
> **กด F8 แล้วเกมถ่ายภาพหน้าจอ / หน้าตั้งค่าไม่ขึ้น?** F8 เป็นปุ่มถ่ายภาพของเกมด้วย — เปิดไฟล์
> **`Settings - PoE Price Check.exe`** ในโฟลเดอร์เดียวกัน (หรือเปิดโปรแกรมซ้ำ) หน้าตั้งค่าจะขึ้นมาเอง แล้วเปลี่ยนปุ่มได้ที่ "ปุ่มเปิดหน้านี้"
>
> F9/F7/F6/F8 เปลี่ยนได้ในหน้า Settings. สแกน **ทั้งจอ** เสมอ ไม่ต้องเลือกพื้นที่
>
> **มีหลายจอ?** โปรแกรมหาเองว่าเกมอยู่จอไหน แล้วอ่าน + โชว์ราคาที่จอนั้น
>
> **ตัวหนังสือเล็กไป?** กด F8 → "ขนาดตัวหนังสือราคา" เลือกได้ ปกติ / ใหญ่ / ใหญ่มาก / ใหญ่สุด
> (จอ 1440p / 4K ตัวหนังสือโตตามความละเอียดให้อยู่แล้ว)

## โหมดจำรูป F7 (หน้าต่างที่ไม่มีชื่อ — ตั้งแต่ v0.1.12)

หน้าต่าง Ritual / กระเป๋า / stash มีแต่ไอคอน ไม่มีชื่อให้ OCR อ่าน → เลื่อนเมาส์ออกจากไอเทม แล้วกด
**F7** โปรแกรมจะเทียบรูปในแต่ละช่องกับไอคอนของ poe.ninja แล้วขึ้นราคา **ต่อ 1 ชิ้น** ในช่องนั้น
(กดอีกครั้ง = ซ่อน). ครั้งแรกโหลดรูปไอคอนก่อน ~12 MB ครั้งเดียว

- ไอคอนหน้าตัวเลข = หน่วยเงินที่ใช้อยู่ → กด **F6** เปลี่ยนเป็น divine / exalted / chaos ได้ทันที
- ลงท้าย `+` = รูปนี้เป็นได้หลายอย่าง (Greater/Perfect, เจมหลาย level, ยูนีคหลายฐาน)
  ราคาอย่างน้อยเท่านี้ → กด Ctrl+C ดูตัวจริง
- ช่องที่ไม่มั่นใจจะเว้นไว้ ไม่เดา · rare/magic ตีราคาไม่ได้
- ยังไม่รองรับ quad tab และแท็บที่ช่องไม่เป็นตาราง (เช่น currency tab)

## โหมด Ctrl+C (แม่นกว่า F9 — ตั้งแต่ v0.1.11)

เอาเมาส์ชี้ไอเทมในเกมแล้วกด **Ctrl+C** (ฟีเจอร์ของเกมเองที่ก๊อปข้อความไอเทม) → ราคาขึ้น
ข้างเมาส์ทันที หายเองใน 15 วินาที (หรือกด F9 ซ่อน). โปรแกรมแค่ **อ่าน** ข้อความที่เกมก๊อปให้
ไม่ได้กดปุ่มแทน — ได้ชื่อ + ฐานเป๊ะ ไม่ต้องพึ่ง OCR และ**ใช้กับเกมภาษาไทยได้**
(ตั้งแต่ v0.1.15 — ส่วน F9 อ่านได้แค่ชื่ออังกฤษ):

- **ยูนีค** ได้ราคาของ **ฐานนั้นจริง** (เช่น Runemastered ราคาต่างจากฐานปกติมาก) · บอกถ้ายังไม่ identify
- **currency / เจม** คูณจำนวนกองให้ (เช่น 20x Divine Orb)
- rare / magic ตีราคาตาม mod ไม่ได้ (ไม่มีข้อมูลใน poe.ninja)

**ราคาเทรดจริงจาก GGG (เลือกเปิดเอง):** ติ๊ก F8 → "ถามราคาเทรดจริงจาก pathofexile.com"
→ กด Ctrl+C บนยูนีค จะขึ้นอีกบรรทัดเป็นราคาจากเว็บเทรด = **ค่ากลางของ 10 ชิ้นที่ซื้อได้ทันที
ถูกสุด** + จำนวนที่ขายอยู่. แม่นกว่า poe.ninja สำหรับยูนีคที่คนขายน้อย. **ปิดไว้เป็นค่าเริ่มต้น**
เพราะต่อเน็ตเพิ่มอีกที่ — ไม่ใช้บัญชี/cookie ของคุณ, ถามเฉพาะตอนกด, จำผล 10 นาที (ดู SECURITY.md).
ถ้าถามถี่เกิน GGG จะให้พักสักครู่ — โปรแกรมบอกบนป้ายว่าต้องรอกี่วินาที

**ราคา (cache):** ดึงอัตโนมัติตั้งแต่ **เปิดโปรแกรม** — รอ status มุมซ้ายบนขึ้น
**"พร้อม! ได้ราคา N รายการ"** สักครู่ (ครั้งแรกใช้เวลานิดนึง) จากนั้นรีเฟรชเองทุก 30 นาที (ปรับเป็น 10 / 15 / 60 นาทีได้ในหน้าตั้งค่า F8)
→ **ปกติไม่ต้องกด refresh เอง**

ต้องกด refresh เองเฉพาะตอน: status ขึ้น **"ดึงราคาไม่ได้"** (เน็ตมีปัญหาตอนเปิด) หรืออยาก
ได้ราคาล่าสุดทันทีไม่ต้องรอรอบรีเฟรช → กด **F8 → "ดึงราคาใหม่ตอนนี้"** → กด F9 อ่านใหม่

**ลีก: เปลี่ยนให้เองอัตโนมัติ** — ตอนเปิดโปรแกรม (และตอนกด "ดึงราคาใหม่ตอนนี้") ถ้าลีกที่ตั้งไว้
จบไปแล้ว โปรแกรมจะย้ายไปลีกปัจจุบันให้เอง **softcore ไป softcore, HC ไป HC** และบอกบนจอว่าย้ายจากไหนไปไหน
→ **ลีกใหม่มาไม่ต้องโหลดโปรแกรมใหม่**. Standard / Hardcore / ชื่อที่พิมพ์เองจะไม่ถูกเปลี่ยน.
อยากเลือกเองก็ได้ในหน้า Settings (F8) — รายชื่อในดรอปดาวน์ดึงจาก poe.ninja

**ไอเทมใหม่:** ชื่อไอเทมดึงจาก poe.ninja ทุกรอบ — ไอเทมใหม่ในหมวดข้างล่างตีราคาได้เอง
ไม่ต้องอัปเดตโปรแกรม. ต้องอัปเดตเฉพาะตอน poe.ninja เพิ่ม "หมวด" ใหม่ทั้งหมวด
(เช่นลีก Conquerors เพิ่มหมวด Forgemarks & Bloodmarks — รองรับแล้วตั้งแต่ v0.1.9)

## หมวดที่เช็คราคาได้

Currency · Fragments · Uncut Gems · Lineage Support Gems · Essences · Soul Cores ·
Idols · Runes · Expedition · **Verisium** (รวม Alloy) · **Omens** · **Abyssal Bones** ·
**Breach Catalysts** · **Liquid Emotions** · **Forgemarks & Bloodmarks** (Sanguar / Iron / Hide / Gold / Bloodvial)

**ยูนีค (ตั้งแต่ v0.1.10):** Weapons · Armours · Accessories · Flasks · Charms · Jewels ·
Relics · Unique Tablets

> ของในหมวดพวกนี้ ถ้า OCR อ่านชื่อออก = เช็คราคาได้
>
> **ราคายูนีคเป็นราคาคร่าว ๆ** — คือราคาเฉลี่ยที่ poe.ninja โชว์สำหรับชื่อนั้น ไม่ได้ดู roll /
> corrupt / socket ของชิ้นที่ถืออยู่จริง. ถ้าชื่อเดียวมีหลายแบบ (เช่นฐานปกติกับ Runemastered)
> จะใช้ราคาของแบบที่ขายกันเยอะสุด. ยูนีคที่ยังไม่ identify (เห็นแค่ชื่อฐาน) ตีราคาไม่ได้
>
> **ยังไม่รองรับ:** Precursor Tablets, Atziri's Temple, เจมตัด (Gems)

---

# สำหรับนักพัฒนา

## โครงสร้าง

```
poe_price/
  models.py      โครงข้อมูล PriceEntry / PriceSnapshot
  normalizer.py  ปรับชื่อให้เป็นมาตรฐาน (API กับ OCR match กันได้)
  client.py      ยิง poe.ninja PoE2 exchange API + parse JSON
  leagues.py     รายชื่อลีก + ย้ายลีกอัตโนมัติเมื่อลีกที่ตั้งไว้จบแล้ว
  matcher.py     fuzzy matching: gem -> exact -> prefix -> fuzzy (Levenshtein)
  repository.py  cache + auto-refresh (ดีฟอลต์ 30 นาที) + ค้นราคา (get / match)
  capture.py     จับภาพหน้าจอด้วย ctypes ล้วน
  ocr/           อ่านข้อความจากภาพ (pluggable engine: base.py + windows_ocr.py)
  scan.py        รวม capture + OCR + match
  icon_match.py  จำรูป: หาตารางช่อง + เทียบไอคอน (Python ล้วน)
  icons.py       จำรูป: โหลด/เก็บรูปไอคอน + ถอดรหัสรูปด้วย winrt
  icon_scan.py   จำรูป: รวม ย่อภาพ + หาตาราง + ราคา (ปุ่ม F7)
  config.py      เก็บค่าตั้งค่า (JSON ที่ %LOCALAPPDATA%\PoePriceHelper)
  overlay.py     หน้าต่างโปร่งแสง คลิกทะลุ วาดราคา (tkinter + ctypes)
  clipboard.py   โหมด Ctrl+C: เลขลำดับ clipboard + ตำแหน่งเมาส์ (อ่านอย่างเดียว)
  item_text.py   แยกข้อความไอเทมที่เกมก๊อปให้ (ชื่อ / ฐาน / rarity / จำนวนกอง)
  clip_price.py  ตีราคาไอเทมจาก Ctrl+C (exact + ราคายูนีคแยกตามฐาน)
  trade.py       ราคาเทรดจริงจาก GGG (เลือกเปิดเอง, rate limit + cache)
  hotkeys.py     global hotkey (RegisterHotKey, ctypes)
  settings.py    หน้าต่างตั้งค่า (ttk)
  app.py         ตัวโปรแกรมหลัก (overlay + hotkey + worker)
  __main__.py    CLI เช็คราคา
run.py           entry point (สำหรับ build .exe)
tests/           เทสต์ offline (ไม่ยิงเน็ต/ไม่แตะหน้าจอ)
```

## ใช้เป็น library

```python
from poe_price import PriceRepository

repo = PriceRepository(league="Conquerors of Wraeclast")
repo.fetch()
entry = repo.get("Divine Orb")          # exact -> PriceEntry | None
result = repo.match("divlne orb")       # fuzzy: ทนชื่อเพี้ยน (สำหรับ OCR)
if result.matched():
    print(result.key, result.entry.divine_value, result.entry.chaos_value)
```

## รันเทสต์

```bash
py -m unittest discover -s tests -v
```

## API & การจับคู่ราคา

`GET https://poe.ninja/poe2/api/economy/exchange/current/overview?league=<ลีก>&type=<หมวด>`

ดึง 15 หมวด (type ภายในบางตัวไม่ตรง slug): `Currency`, `Fragments`, `UncutGems`,
`LineageSupportGems`, `Essences`, `SoulCores`, `Idols`, `Runes`, `Expedition`,
`Verisium`, `Ritual`, `Abyss`, `Breach`, `Delirium`, `Forgemarks`.

ยูนีค: `GET https://poe.ninja/poe2/api/economy/stash/current/item/overview?league=<ลีก>&type=<หมวด>`
— `UniqueWeapons`, `UniqueArmours`, `UniqueAccessories`, `UniqueFlasks`, `UniqueCharms`,
`UniqueJewels`, `UniqueSanctumRelics`, `UniqueTablets` (ชื่อซ้ำเลือก non-corrupted ที่ listing
เยอะสุด; ชื่อชนกับ exchange ให้ exchange ชนะ). ราคาแปลงเป็น divine /
exalted / chaos ผ่าน `core.rates`. การจับคู่ชื่อ: gem (ปักหมุดชนิด+เลเวล) → exact →
prefix (≥10 ตัว) → fuzzy Levenshtein (>0.84) + แก้ OCR อ่านเลขเพี้ยน (1↔l/I) ใน parse_quantity

## การใช้ทรัพยากร

- **ไม่มีราคาโชว์ = ซ่อนหน้าต่าง overlay** — ไม่ให้ Windows ต้องผสมภาพทับเกมทุกเฟรม (GPU).
  ข้อความสถานะมุมซ้ายบนจึงหายเองใน 10-30 วินาที (โปรแกรมยังทำงานอยู่ กดปุ่มได้ตามปกติ)
- **ลำดับความสำคัญต่ำกว่าปกติ** — แย่ง CPU กันเมื่อไหร่ เกมได้ก่อน
- **สแกนเฉพาะตอนกดปุ่ม** ไม่มีการจับภาพ/OCR วนเบื้องหลัง
- คลังไอคอนของ F7 (~40 MB) ถูกทิ้งเมื่อไม่ได้กด F7 นาน 3 นาที

---

# เครดิต & ข้อมูลราคา (Credits)

**ผู้ร่วมพัฒนา** — ขอบคุณที่ช่วยเขียนโค้ดให้โปรแกรมนี้ 🙏

- [Sup-Film](https://github.com/Sup-Film) — F7 เร็วขึ้นหลายเท่า, แก้ราคาผิดลีก, อ่าน clipboard เฉพาะในเกม ([#1](https://github.com/nokranger/poe-price-check/pull/1), [#2](https://github.com/nokranger/poe-price-check/pull/2), [#3](https://github.com/nokranger/poe-price-check/pull/3))
- [KEWI-hub](https://github.com/KEWI-hub) — ซ่อน overlay ตอนไม่ใช้, กันปุ่มลัดตาย, ราคาไม่ถูกปัดเป็น 0, ลดการใช้เครื่อง ([#4](https://github.com/nokranger/poe-price-check/pull/4)), Ctrl+C กับเกมภาษาไทย ([#5](https://github.com/nokranger/poe-price-check/pull/5))

ข้อมูลราคาทั้งหมดมาจาก **[poe.ninja](https://poe.ninja/poe2)** — ขอบคุณที่ทำข้อมูลเศรษฐกิจ
PoE2 ให้ชุมชนใช้ฟรี 🙏 โปรแกรมนี้ดึงข้อมูลแบบ **เบามือ** (cache + รีเฟรชทุก 30 นาที,
อ่านอย่างเดียว ไม่ redistribute) โปรแกรมนี้ไม่ได้สังกัด poe.ninja หรือ Grinding Gear Games

ราคาเทรดจริง (ถ้าเปิดเอง) มาจาก Trade API ของ [pathofexile.com](https://www.pathofexile.com/trade2) —
ถามทีละชิ้นตามที่ผู้เล่นกด และทำตาม rate limit ที่ GGG กำหนด

# สนับสนุน (Support)

โปรแกรมนี้ฟรีและโอเพนซอร์สเต็มตัว ไม่มีล็อกฟีเจอร์ ไม่มีโฆษณา
ถ้าอยากสนับสนุนให้พัฒนาต่อ → **สมัครสมาชิกช่อง [Nokranger (YouTube)](https://www.youtube.com/c/NokrangerChannel/join)** 🙏
(หรือกดได้จากในแอป: หน้า Settings → ปุ่ม F8)

# License

[MIT License](LICENSE) © Nokranger

โอเพนซอร์ส ใช้/แก้/แจกต่อได้อย่างอิสระ
