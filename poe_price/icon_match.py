"""จำไอเทมจาก "รูปไอคอน" ในตาราง (Ritual, กระเป๋า, stash) — Python ล้วน ไม่แตะจอ/เน็ต.

ใช้กับหน้าต่างที่ไม่มีชื่อให้ OCR อ่าน. ทำงานบนภาพที่ย่อให้ 1 ช่อง = CELL พิกเซลแล้ว:
  1. find_grids   หาตารางช่อง จากเส้นคั่นที่ห่างเท่ากันทุก CELL พิกเซล
  2. match_grid   ช่องที่มีของ (พื้นหลังสี) -> เทียบกับรูปทุกตัวที่ขนาดช่องเท่ากัน

การเทียบทำสองชั้นให้เร็วพอโดยไม่ต้องพึ่ง numpy: ชั้นหยาบ 8x8 ต่อช่องคัดเหลือไม่กี่ตัว
แล้วชั้นละเอียด 16x16 ตัดสิน. คะแนน = normalized correlation รวมทุกช่องสี (1.0 = เหมือนเป๊ะ)
จึงทนความสว่างต่างกัน แต่ยังแยก omen ที่รูปทรงเดียวกันคนละสีได้.

งานหนักทั้งหมดใช้เลขจำนวนเต็มยาวของ Python แทน SIMD: หนึ่งเลขแบ่งเป็นช่องละ 16/32/64 บิต
ช่องละหนึ่งค่า การบวก/คูณครั้งเดียวจึงทำทุกช่องพร้อมกันใน C. ขนาดช่องเผื่อผลรวมสูงสุดไว้แล้วเสมอ
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from itertools import repeat
from math import sqrt, sumprod
from operator import itemgetter
from struct import unpack

CELL = 32               # พิกเซลต่อช่อง หลังย่อภาพแล้ว
COARSE = 8              # พิกเซลต่อช่อง ของชั้นหยาบ (คัดตัวเลือก)
FINE = 16               # พิกเซลต่อช่อง ของชั้นละเอียด (ตัดสิน) — ละเอียดกว่านี้กลับแย่ลง เพราะ
                        # ตำแหน่งที่เหลื่อมกันแค่เศษพิกเซลก็ทำให้ลายเล็ก ๆ ไม่ตรงกันแล้ว

# ขนาดช่องต่อความสูงหน้าต่างเกม (1080p = 52.67px) — UI ของ PoE ยืดตามความสูงจออย่างเดียว
CELL_PER_HEIGHT = 52.67 / 1080
# โหมดจอย (controller UI) วาดกระเป๋าใหญ่กว่าตาราง Ritual ที่เปิดคู่กันเล็กน้อย -> ต้องลองทั้งสองขนาด
CELL_SCALES = (1.0, 54.0 / 52.67)

MIN_SCORE = 0.84        # ภาพจริง: ของที่ถูกได้ 0.89-0.99, ของที่ไม่มีในฐานราคาได้ไม่เกิน 0.80
CLEAR_SCORE = 0.80      # ต่ำกว่า MIN_SCORE ได้ถึงเท่านี้ ถ้าทิ้งห่างตัวรองชัดเจน (CLEAR_GAP)
CLEAR_GAP = 0.10
TIE_MARGIN = 0.04       # ตัวรองห่างไม่ถึงเท่านี้ = แยกไม่ออก
# ชิ้นที่เริ่มจากช่องที่ดูว่างต้องมั่นใจกว่าปกติ: ในจอสังเคราะห์ ส่วนหนึ่งของของชิ้นใหญ่ที่ไม่รู้จัก
# หลุดมาเป็นของชิ้นเล็กได้คะแนนถึง 0.91 (ของจริงบนภาพจริงได้ 0.89-0.99)
HIDDEN_MIN_SCORE = 0.93
_TOP = 8                # จำนวนตัวที่ผ่านจากชั้นหยาบไปชั้นละเอียด
_COARSE_START = 0.45    # ชั้นหยาบก่อนเลื่อน: ต่ำกว่านี้ไม่มีทางใช่
_COARSE_MIN = 0.6       # ชั้นหยาบหลังเลื่อน: ต่ำกว่านี้ไม่ส่งไปชั้นละเอียด
_ALPHA_MIN = 76         # พิกเซลไอคอนที่ใสกว่านี้ไม่เอามาเทียบ
_NAVY = (50, 5, 5)      # พื้นหลังช่องที่มีของ (B, G, R) — ใช้ในชั้นหยาบ

_LINE_CONTRAST = 20     # เส้นตารางต้องสว่างกว่าพิกเซลข้าง ๆ เท่านี้ (รวมสองข้าง)
_MAX_COLS = 12          # ตารางของใน PoE (กระเป๋า / Ritual / stash) กว้าง 12 ช่องเสมอ
_MIN_GRID_CELLS = 12    # เล็กกว่านี้ถือว่าเป็นลายพื้นหลัง ไม่ใช่ตารางจริง


@dataclass(frozen=True, slots=True)
class Grid:
    """ตารางที่เจอ: มุมซ้ายบน (พิกเซลของภาพที่ย่อแล้ว) + จำนวนช่อง + ระยะห่างช่องที่วัดได้จริง
    (ใกล้ CELL แต่ไม่เป๊ะ — ถ้าไม่วัด ความคลาดเคลื่อนจะสะสมจนช่องท้าย ๆ เหลื่อมไปหลายพิกเซล)."""

    x: float
    y: float
    cols: int
    rows: int
    pitch_x: float = CELL
    pitch_y: float = CELL

    def cell(self, i: int, j: int) -> tuple[int, int]:
        """มุมซ้ายบนของช่อง (คอลัมน์ i, แถว j)."""
        return round(self.x + i * self.pitch_x), round(self.y + j * self.pitch_y)


@dataclass(frozen=True, slots=True)
class IconHit:
    """ของหนึ่งชิ้นที่จำได้. x,y,w,h เป็นพิกเซลของภาพที่ย่อแล้ว.
    icons = ไอคอนที่คะแนนใกล้กันจนแยกไม่ออก (ตัวแรก = คะแนนสูงสุด)."""

    x: int
    y: int
    w: int
    h: int
    icons: tuple[str, ...]
    score: float


# ---- ไอคอนต้นแบบ -----------------------------------------------------------


class IconTemplate:
    """ไอคอนหนึ่งรูป: BGRA premultiplied ขนาด (w*CELL) x (h*CELL)."""

    __slots__ = ("key", "w", "h", "pixels", "coarse", "_fine")

    def __init__(self, key: str, w: int, h: int, pixels: bytes, coarse: bytes | None = None) -> None:
        if len(pixels) != w * h * CELL * CELL * 4:
            raise ValueError(f"ขนาดไอคอนไม่ตรง: {key}")
        self.key, self.w, self.h, self.pixels = key, w, h, pixels
        self.coarse = coarse if coarse is not None else shrink(pixels, w * CELL, h * CELL, CELL // COARSE)
        self._fine: dict[int, _Art] = {}

    def fine(self, digits: int) -> _Art:
        """รูปของชั้นละเอียด โดยเว้นที่ให้เลขจำนวนกว้าง digits (สร้างครั้งแรกที่ใช้)."""
        art = self._fine.get(digits)
        if art is None:
            small = shrink(self.pixels, self.w * CELL, self.h * CELL, CELL // FINE)
            art = self._fine[digits] = _Art(small, self.w, self.h, FINE, digits)
        return art


class IconLibrary:
    """ไอคอนทั้งหมด จัดกลุ่มตามขนาดช่อง. รูปที่พิกเซลเหมือนกันเป๊ะเทียบครั้งเดียว
    ไม่งั้นรูปฝาแฝดจะแย่งที่กันใน _TOP แล้วตัวที่ราคาถูกสุดอาจหลุดไป."""

    def __init__(self, icons=()) -> None:
        self.by_shape: dict[tuple[int, int], list[IconTemplate]] = {}
        self.same: dict[str, list[str]] = {}  # key ของตัวแทน -> ทุก key ที่ใช้รูปเดียวกัน
        groups: dict[tuple[int, int, bytes], list[str]] = {}
        for icon in icons:
            picture = icon.w, icon.h, icon.pixels
            keys = groups.get(picture)
            if keys is None:
                keys = groups[picture] = self.same[icon.key] = []
                self.by_shape.setdefault((icon.w, icon.h), []).append(icon)
            keys.append(icon.key)
        self._sheets: dict[tuple[int, int], _Sheet] = {}

    def sheet(self, shape: tuple[int, int]) -> _Sheet:
        sheet = self._sheets.get(shape)
        if sheet is None:
            sheet = self._sheets[shape] = _Sheet(self.by_shape[shape])
        return sheet

    def __len__(self) -> int:
        return sum(map(len, self.same.values()))


def shrink(pixels: bytes, w: int, h: int, step: int) -> bytes:
    """ย่อภาพ 4 channel ลง step เท่า (เฉลี่ยทั้งบล็อก ปัดลง). step = 2 หรือ 4; w, h หาร step ลงตัว."""
    # หนึ่งช่องสี = 16 บิต (พอสำหรับ 16 x 255) แล้วเลื่อนบิตแทนการหาร
    px = memoryview(pixels).cast("I")  # 1 ตัว = 1 พิกเซล
    size = w * h * 4 // (step * step)
    wide = bytearray(size * 2)
    total = 0
    for dy in range(step):
        for dx in range(step):
            wide[::2] = b"".join([px[y * w + dx:(y + 1) * w:step].tobytes() for y in range(dy, h, step)])
            total += int.from_bytes(wide, "little")
    return (total >> (step * step).bit_length() - 1).to_bytes(size * 2, "little")[::2]


# ภาพที่เอามาเทียบเรียงแบบแยกสี: B ทุกพิกเซล, G ทุกพิกเซล, R ทุกพิกเซล.
# "ตำแหน่ง" ในส่วนนี้ = ลำดับในการเรียงแบบนั้น


class _Art:
    """รูปไอคอนย่อแล้ว เก็บเฉพาะพิกเซลที่ใช้เทียบ (ทึบพอ และไม่ถูกเลขจำนวน/ตราบัง).
    digits = ความกว้างที่เว้นให้เลขจำนวน (/32 ช่อง). usable = เหลือพิกเซลพอจะเทียบไหม."""

    __slots__ = ("where", "usable", "pick", "pick_pixels", "_colours", "_clear")

    def __init__(self, small: bytes, w: int, h: int, cell: int, digits: int = 9) -> None:
        width, count = w * cell, w * h * cell * cell
        # ของที่ซ้อนได้ (ช่องเดียว) มีเลขจำนวนทับมุมซ้ายบน หรือขวาล่าง -> ไม่เอามาเทียบ
        stackable = w == h == 1
        tl_w, tl_h = cell * digits // 32, cell * 11 // 32
        # ขวาล่าง: เลข level / ตรา "จองไว้" ของ Ritual
        br_x, br_y = cell - cell * 17 // 32, cell - cell * 14 // 32
        alpha = small[3::4]
        pixels = []
        for p, a in enumerate(alpha):
            if a > _ALPHA_MIN:
                y, x = divmod(p, width)
                if not (stackable and ((x < tl_w and y < tl_h) or (x >= br_x and y >= br_y))):
                    pixels.append(p)
        self.where = tuple(p + c * count for c in range(3) for p in pixels)
        self.usable = len(pixels) >= max(2, cell * cell * 0.08)
        if self.usable:
            self.pick, self.pick_pixels = itemgetter(*self.where), itemgetter(*pixels)
            self._colours = [[small[p * 4 + c] * 255 for p in pixels] for c in range(3)]
            self._clear = [255 - alpha[p] for p in pixels]

    def on(self, bg) -> _Template | None:
        """แม่แบบของรูปนี้เมื่อวางบนพื้นหลังสี bg. None = รูปใส/เรียบเกินจะเทียบ."""
        if not self.usable:
            return None
        values = [v + b * k for colour, b in zip(self._colours, bg) for v, k in zip(colour, self._clear)]
        template = _Template(self, values)
        return template if template.var > 0.5 else None


class _Template:
    """สีของรูปบนพื้นหลังหนึ่งสี (x255 จึงเป็นจำนวนเต็มเป๊ะ) + ค่าสถิติที่ใช้คิดคะแนน."""

    __slots__ = ("art", "values", "total", "var")

    def __init__(self, art: _Art, values: list[int]) -> None:
        self.art, self.values, self.total = art, values, sum(values)
        self.var = sumprod(values, values) - self.total * self.total / len(values)


class _Sheet:
    """ไอคอนชั้นหยาบทุกตัวของขนาดหนึ่ง มัดรวมกันเพื่อเทียบกับภาพเดียวพร้อมกันหมด:
    เลขตัวที่ k = ค่าที่ตำแหน่ง k ของทุกไอคอน ไอคอนละ 32 บิต. สีปัดเหลือ 8 บิตให้พอช่อง
    (ใช้คัดตัวเลือกเท่านั้น คะแนนจริงคิดใหม่จาก _Strip)."""

    def __init__(self, icons: list[IconTemplate]) -> None:
        self.icons: list[IconTemplate] = []
        self.templates: list[_Template] = []
        self._stats: list[tuple[int, float, float]] = []  # (จำนวนค่า, ค่าเฉลี่ย, var) ของแม่แบบ
        colours, masks = [], []
        for icon in icons:
            template = _Art(icon.coarse, icon.w, icon.h, COARSE).on(_NAVY)
            if template is None:
                continue
            count = icon.w * icon.h * COARSE * COARSE
            row, mask = [0] * (count * 3), bytearray(count)
            rounded = _Template(template.art, [(v + 127) // 255 for v in template.values])
            for p, v in zip(template.art.where, rounded.values):
                row[p] = v
                mask[p % count] = 1
            self.icons.append(icon)
            self.templates.append(template)
            n = len(rounded.values)
            self._stats.append((n, rounded.total / n, rounded.var))
            colours.append(row)
            masks.append(mask)
        self._colours = [int.from_bytes(array("I", column).tobytes(), "little") for column in zip(*colours)]
        self._masks = [int.from_bytes(array("I", column).tobytes(), "little") for column in zip(*masks)]

    def scores(self, patch: bytes) -> list[float]:
        """คะแนนของภาพนี้กับไอคอนทุกตัว (ลำดับเดียวกับ self.icons)."""
        if not self.icons:
            return []
        third = len(patch) // 3
        bgr = list(zip(patch[:third], patch[third:2 * third], patch[2 * third:]))
        lanes = f"<{len(self.icons)}I"
        size = len(self.icons) * 4
        dots, totals, squares = (
            unpack(lanes, sumprod(columns, factors).to_bytes(size, "little"))
            for columns, factors in (
                (self._colours, patch),
                (self._masks, [b + g + r for b, g, r in bgr]),
                (self._masks, [b * b + g * g + r * r for b, g, r in bgr])))
        return [(d - t * mean) / sqrt(v * var) if (v := q - t * t / n) > 1.0 else 0.0
                for d, t, q, (n, mean, var) in zip(dots, totals, squares, self._stats)]


_SQUARE_LOW = bytes(v * v & 255 for v in range(256))
_SQUARE_HIGH = bytes(v * v >> 8 for v in range(256))


class _Strip:
    """ภาพจุดเดียวกันที่เลื่อนไปหลายระยะ มัดรวมกันเพื่อเทียบกับแม่แบบเดียวพร้อมกันหมด:
    เลขตัวที่ k = ค่าที่ตำแหน่ง k ของทุกระยะ ระยะละ 64 บิต."""

    def __init__(self, patches: list[bytes]) -> None:
        self._count = len(patches)
        stride = 8 * self._count
        size = len(patches[0]) * stride
        wide = bytearray(size)
        both = bytearray(size)  # 32 บิตล่าง = ค่า, 32 บิตบน = ค่ายกกำลังสอง
        for k, patch in enumerate(patches):
            wide[k * 8::stride] = patch
            both[k * 8::stride] = patch
            both[k * 8 + 4::stride] = patch.translate(_SQUARE_LOW)
            both[k * 8 + 5::stride] = patch.translate(_SQUARE_HIGH)
        third = size // 3
        summed = sum(int.from_bytes(both[i:i + third], "little") for i in range(0, size, third))
        little = repeat("little")
        self._colours = list(map(int.from_bytes, unpack(f"{stride}s" * (size // stride), wide), little))
        self._pixels = list(map(int.from_bytes, unpack(f"{stride}s" * (third // stride),
                                                       summed.to_bytes(third, "little")), little))

    def scores(self, template: _Template) -> list[float]:
        """คะแนนของแม่แบบนี้ที่แต่ละระยะ (ลำดับเดียวกับ patches)."""
        art, k = template.art, self._count
        dots = unpack(f"<{k}Q", sumprod(art.pick(self._colours), template.values).to_bytes(8 * k, "little"))
        sums = unpack(f"<{2 * k}I", sum(art.pick_pixels(self._pixels)).to_bytes(8 * k, "little"))
        n, var = len(template.values), template.var
        mean = template.total / n
        return [(d - t * mean) / sqrt(v * var) if (v := q - t * t / n) > 1.0 else 0.0
                for d, t, q in zip(dots, sums[::2], sums[1::2])]


class _View:
    """ภาพหน้าจอแถว top..bottom ที่ย่อไว้ทุกจุดเริ่มแล้ว — หยิบภาพย่อที่ตำแหน่งไหนก็ได้โดยไม่ต้องคำนวณซ้ำ."""

    def __init__(self, pixels: bytes, width: int, top: int, bottom: int) -> None:
        self._width, self._top, self._bottom = width, top, bottom
        area = pixels[top * width * 4:bottom * width * 4]
        count = width * (bottom - top)
        low = int.from_bytes(b"\xff\0" * count, "little")
        self._planes: dict[int, list[bytes]] = {2: [], 4: []}
        for c in range(3):
            wide = bytearray(count * 2)
            wide[::2] = area[c::4]
            v = int.from_bytes(wide, "little")
            for step in (2, 4):  # ผลรวม 2x2 ต่อกันสี่บล็อก = ผลรวม 4x4
                v += v >> 8 * step
                v += v >> 8 * step * width
                self._planes[step].append(((v >> step) & low).to_bytes(count * 2, "little")[::2])

    def patch(self, step: int, x: int, y: int, w: int, h: int) -> bytes | None:
        """พื้นที่ (x, y, w, h) ย่อลง step เท่า เรียงแบบแยกสี. None = เลยขอบภาพ."""
        if x < 0 or y < self._top or x + w > self._width or y + h > self._bottom:
            return None
        first = (y - self._top) * self._width + x
        starts = range(first, first + h * self._width, step * self._width)
        return b"".join([plane[s:s + w:step] for plane in self._planes[step] for s in starts])


# ---- หาตาราง ---------------------------------------------------------------


def _line_bits(rows: list[bytes], length: int) -> list[int]:
    """rows = แถวพิกเซลที่สุ่มมา. คืน bits[x] = จำนวนเต็มที่ byte ที่ i เป็น 1 ถ้าแถว i
    มีเส้นสว่างบาง ๆ ที่ตำแหน่ง x (±1 พิกเซล)."""
    # ช่องละ 16 บิต: บิตบนสุดติดเมื่อ 2a - b - c > _LINE_CONTRAST (a = พิกเซลกลาง ห่าง b, c ข้างละ 2)
    count = length * len(rows)
    wide = bytearray(count * 2)
    wide[::2] = b"".join(rows)
    v = int.from_bytes(wide, "little")
    bias = int.from_bytes((0x7FFF - _LINE_CONTRAST).to_bytes(2, "little") * count, "little")
    ones = int.from_bytes(b"\1\0" * count, "little")
    over = (((v >> 32 << 1) + bias - v - (v >> 64)) >> 15) & ones
    flags = b"\0\0" + over.to_bytes(count * 2, "little")[::2]
    # สองพิกเซลริมแต่ละข้างไม่มีเพื่อนบ้านครบ -> ไม่นับเป็นเส้น
    raw = [int.from_bytes(flags[x:count:length], "little") if 2 <= x < length - 2 else 0
           for x in range(length)]
    return [(raw[x - 1] if x else 0) | raw[x] | (raw[x + 1] if x + 1 < length else 0)
            for x in range(length)]


_SAMPLE = 2             # สุ่มทุกกี่แถว ตอนหาเส้น
_SEG = CELL // _SAMPLE  # จำนวนแถวที่สุ่มต่อหนึ่งช่อง
_SEG_MASK = (1 << (8 * _SEG)) - 1


def _phases(bits: list[int], limit: int = 6) -> list[int]:
    """ตำแหน่งเริ่ม (mod CELL) ที่มีเส้นห่างกัน CELL พอดีมากที่สุด."""
    votes = [0] * CELL
    for x in range(len(bits) - CELL):
        votes[x % CELL] += (bits[x] & bits[x + CELL]).bit_count()
    out: list[int] = []
    for p in sorted(range(CELL), key=votes.__getitem__, reverse=True):
        if all(min(abs(p - q), CELL - abs(p - q)) > 2 for q in out):
            out.append(p)
        if len(out) == limit:
            break
    return out


def _trim(part: set[tuple[int, int]], px: int, py: int) -> Grid | None:
    """กลุ่มช่อง -> ตารางสี่เหลี่ยม: ตัดแถว/คอลัมน์ริมที่เต็มไม่ถึงครึ่งทิ้ง (ฉากหลังที่บังเอิญ
    มีเส้นต่อออกไปจากตารางจริง). คืน None ถ้าเหลือเล็กเกินจะเป็นตาราง."""
    i0, i1 = min(i for i, _ in part), max(i for i, _ in part)
    j0, j1 = min(j for _, j in part), max(j for _, j in part)
    while i0 <= i1 and j0 <= j1:
        cols, rows = i1 - i0 + 1, j1 - j0 + 1
        if sum((i0, j) in part for j in range(j0, j1 + 1)) * 2 < rows:
            i0 += 1
        elif sum((i1, j) in part for j in range(j0, j1 + 1)) * 2 < rows:
            i1 -= 1
        elif sum((i, j0) in part for i in range(i0, i1 + 1)) * 2 < cols:
            j0 += 1
        elif sum((i, j1) in part for i in range(i0, i1 + 1)) * 2 < cols:
            j1 -= 1
        elif cols * rows < _MIN_GRID_CELLS or min(cols, rows) < 2:
            return None
        else:
            return Grid(px + i0 * CELL, py + j0 * CELL, cols, rows)
    return None


def _take_connected(cells: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """ดึงกลุ่มช่องที่ติดกันออกมาหนึ่งกลุ่ม (ลบออกจาก cells)."""
    stack = [cells.pop()]
    part = set(stack)
    while stack:
        i, j = stack.pop()
        for nb in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if nb in cells:
                cells.remove(nb)
                part.add(nb)
                stack.append(nb)
    return part


def _grow(grid: Grid, pixels: bytes, width: int, height: int, edges) -> Grid:
    """ขยายตารางให้ครบ. แกนที่หาได้ตอนแรกมาจาก "ช่องว่าง" ที่เห็นเส้นชัด — ช่องที่มีของ
    เส้นจะจางจนหลุดไป จึงต่อออกไปทีละแถว/คอลัมน์ ตราบที่ครึ่งหนึ่งยังดูเป็นช่อง."""

    def looks_like_cells(cells) -> float:
        cells = list(cells)
        if any(x < 0 or y < 0 or x + CELL >= width or y + CELL >= height for x, y in cells):
            return 0.0
        return sum(edges(x, y) >= 2 or _background(pixels, width, x, y) is not None
                   for x, y in cells) / len(cells)

    x0, y0, cols, rows = grid.x, grid.y, grid.cols, grid.rows
    while True:
        ys = [y0 + j * CELL for j in range(rows)]
        xs = [x0 + i * CELL for i in range(cols)]
        sides = [
            (looks_like_cells((x, y0 - CELL) for x in xs), "up"),
            (looks_like_cells((x, y0 + rows * CELL) for x in xs), "down"),
        ]
        if cols < _MAX_COLS:
            sides += [
                (looks_like_cells((x0 - CELL, y) for y in ys), "left"),
                (looks_like_cells((x0 + cols * CELL, y) for y in ys), "right"),
            ]
        best, side = max(sides)
        if best < 0.5 or rows > _MAX_COLS * 2:
            return Grid(x0, y0, cols, rows)
        if side == "up":
            y0, rows = y0 - CELL, rows + 1
        elif side == "down":
            rows += 1
        elif side == "left":
            x0, cols = x0 - CELL, cols + 1
        else:
            cols += 1


def find_grids(pixels: bytes, width: int, height: int) -> list[Grid]:
    """หาตารางช่องของทั้งหมดในภาพ (ใหญ่สุดก่อน, ไม่ทับกัน)."""
    green = pixels[1::4]
    vert = _line_bits([green[y * width:(y + 1) * width] for y in range(0, height, _SAMPLE)], width)
    horz = _line_bits([green[x::width] for x in range(0, width, _SAMPLE)], height)
    need = _SEG * 0.6

    def edge(bits: int, start: int) -> bool:
        return ((bits >> (8 * (start // _SAMPLE))) & _SEG_MASK).bit_count() >= need

    def edges(x: int, y: int) -> int:
        """จำนวนด้านของช่องที่เห็นเส้นตาราง (0-4)."""
        return (edge(vert[x], y) + edge(vert[x + CELL], y)
                + edge(horz[y], x) + edge(horz[y + CELL], x))

    found: list[tuple[int, Grid]] = []
    for px in _phases(vert):
        for py in _phases(horz):
            cells = {(i, j)
                     for i, x in enumerate(range(px, width - CELL, CELL))
                     for j, y in enumerate(range(py, height - CELL, CELL))
                     # ต้องเห็นเส้นครบสี่ด้าน และกลางช่องต้องไม่มีเส้น — ไม่งั้นคือลายรก ๆ
                     # ที่มีเส้นเต็มไปหมด ไม่ใช่ตาราง
                     if edge(vert[x], y) and edge(horz[y], x)
                     and edge(vert[x + CELL], y) and edge(horz[y + CELL], x)
                     and not edge(vert[x + CELL // 2], y) and not edge(horz[y + CELL // 2], x)}
            while cells:
                part = _take_connected(cells)
                grid = _trim(part, px, py)
                if grid is not None:
                    found.append((len(part), _grow(grid, pixels, width, height, edges)))

    found.sort(key=lambda f: f[0], reverse=True)
    grids: list[Grid] = []
    for _, g in found:
        if not any(g.x < o.x + o.cols * CELL and o.x < g.x + g.cols * CELL
                   and g.y < o.y + o.rows * CELL and o.y < g.y + g.rows * CELL for o in grids):
            grids.append(g)
    return [_refine(g, green, width, height) for g in grids]


def _refine(grid: Grid, green: bytes, width: int, height: int) -> Grid:
    """วัดตำแหน่งเส้นแต่ละเส้นละเอียดระดับเศษพิกเซล แล้วลากเส้นตรงผ่าน -> จุดเริ่ม + ระยะช่องจริง.
    การเทียบรูปไวต่อการเหลื่อม 2-3 พิกเซลมาก ขั้นตอนนี้จึงสำคัญต่อจำนวนของที่จำได้."""

    def fit(start: float, count: int, length: int, sample) -> tuple[float, float]:
        lines = []  # (ลำดับเส้น, ความแรงของเส้นที่แต่ละตำแหน่งรอบ ๆ จุดที่คาด)
        for k in range(count + 1):
            at = round(start) + k * CELL
            if at - 6 < 0 or at + 6 >= length:
                continue
            lanes = [sample(at + d) for d in range(-6, 7)]
            lines.append((k, [sum(max(0, min(40, a + a - b - c))
                                  for b, a, c in zip(lanes[d - 2], lanes[d], lanes[d + 2]))
                              for d in range(2, 11)]))
        if len(lines) < 3:
            return start, CELL
        # ทุกเส้นต้องเหลื่อมไปทางเดียวกัน -> หาระยะเหลื่อมร่วมก่อน กันไปจับกรอบหน้าต่างแทนเส้นตาราง
        shared = [sum(p[d] for _, p in lines) for d in range(9)]
        common = max(range(9), key=shared.__getitem__)
        points = []
        for k, power in lines:
            span = range(max(0, common - 2), min(9, common + 3))
            peak = max(span, key=power.__getitem__)
            near = range(max(0, peak - 1), min(9, peak + 2))
            total = sum(power[d] for d in near)
            if total:
                points.append((k, round(start) + k * CELL - 4 + sum(d * power[d] for d in near) / total, total))
        weight = sum(w for *_, w in points)
        if len(points) < 3:
            return start, CELL
        mk = sum(k * w for k, _, w in points) / weight
        mp = sum(p * w for _, p, w in points) / weight
        var = sum(w * (k - mk) ** 2 for k, _, w in points)
        pitch = sum(w * (k - mk) * (p - mp) for k, p, w in points) / var
        if abs(pitch - CELL) > 0.7:
            return start, CELL  # เส้นที่จับได้ไม่น่าเชื่อ
        return mp - mk * pitch, pitch

    top, bottom = int(grid.y), min(height, int(grid.y) + grid.rows * CELL)
    left, right = int(grid.x), min(width, int(grid.x) + grid.cols * CELL)
    x, px = fit(grid.x, grid.cols, width, lambda at: green[top * width + at:bottom * width:width * _SAMPLE])
    y, py = fit(grid.y, grid.rows, height, lambda at: green[at * width + left:at * width + right:_SAMPLE])
    return Grid(x, y, grid.cols, grid.rows, px, py)


# ---- เทียบรูป --------------------------------------------------------------


def _background(pixels: bytes, width: int, x: int, y: int) -> tuple[int, int, int] | None:
    """สีพื้นหลังของช่อง ถ้าช่องนั้นมีของ (พื้นน้ำเงิน/เขียว/แดง); None = ช่องว่าง.
    วัดจากขอบในของช่อง ซึ่งไอคอนมักไม่บัง. สีพื้นหลังจริงมีช่องสีเด่นช่องเดียว —
    กรอบทองของชิ้นที่จองไว้ใน Ritual (แดง+เขียว) จึงไม่ถูกนับเป็นพื้นหลัง."""
    ring = []
    for inset in (3, 5):
        for k in range(inset, CELL - 2, 3):
            for px, py in ((k, inset), (k, CELL - 1 - inset), (inset, k), (CELL - 1 - inset, k)):
                i = ((y + py) * width + x + px) * 4
                ring.append((pixels[i], pixels[i + 1], pixels[i + 2]))

    def is_tint(c) -> bool:
        low, mid, top = sorted(c)
        return top - mid >= 14 and mid - low <= 12 and top < 110

    tinted = [c for c in ring if is_tint(c)]
    if len(tinted) < len(ring) * 0.15:  # ไอคอนใหญ่บังพื้นหลังได้เกือบหมด
        return None
    mid = len(tinted) // 2
    return tuple(sorted(c[k] for c in tinted)[mid] for k in range(3))  # type: ignore[return-value]


def _closer(patch: bytes, a: _Template, b: _Template) -> bool:
    """ภาพเหมือนแม่แบบ a มากกว่า b "ชัดเจน" ไหม — ดูเฉพาะจุดที่สองรูปนี้ต่างกัน.
    rune/essence หลายตัวต่างกันแค่ลายเล็ก ๆ ตรงกลาง คะแนนรวมทั้งรูปจึงแทบเท่ากัน."""
    ua, ub = ({p: v / sqrt(t.var) for p, v in zip(t.art.where, t.values)} for t in (a, b))
    both = [i for i in ua if i in ub]
    if len(both) < 60:
        return False
    x = [patch[i] for i in both]
    n = len(both)

    def residual(unit):
        # ปรับความสว่าง/contrast ของแม่แบบให้เข้ากับภาพก่อน แล้วดูส่วนที่เหลือ
        t = [unit[i] for i in both]
        mt, mx = sum(t) / n, sum(x) / n
        var = sumprod(t, t) - n * mt * mt
        gain = (sumprod(t, x) - n * mt * mx) / var if var > 1e-9 else 0.0
        return [(v - mx - gain * (u - mt)) ** 2 for u, v in zip(t, x)]

    shift = (a.total / len(a.values)) / sqrt(a.var) - (b.total / len(b.values)) / sqrt(b.var)
    diff = [abs(ua[i] - ub[i] - shift) for i in both]
    cut = sorted(diff)[-max(30, n // 12)]
    ra, rb = residual(ua), residual(ub)
    pick = [k for k, d in enumerate(diff) if d >= cut]
    return sum(ra[k] for k in pick) < 0.6 * sum(rb[k] for k in pick)


def _match_at(view: _View, x: int, y: int, shape, sheet: _Sheet, bg) -> tuple[float, tuple[str, ...]] | None:
    """(คะแนน, ไอคอนที่น่าจะใช่) ในตำแหน่งนี้; ได้หลายตัว = แยกไม่ออก. None = ไม่มีตัวไหนใช่.
    ลองเลื่อน ±2 พิกเซล เพราะขอบตารางหลังย่อภาพไม่ลงพิกเซลพอดี."""
    w, h = shape[0] * CELL, shape[1] * CELL

    def patches(step: int, offsets) -> dict[tuple[int, int], bytes]:
        """{ระยะเลื่อน: ภาพย่อ} เฉพาะระยะที่ไม่เลยขอบภาพ."""
        return {(dx, dy): patch for dx, dy in offsets
                if (patch := view.patch(step, x + dx, y + dy, w, h)) is not None}

    # ชั้นหยาบ: ลองตรงกลางก่อนทั้งชุด แล้วเลื่อนเฉพาะตัวที่พอมีแวว
    near = patches(CELL // COARSE, ((0, 0), (-2, 0), (2, 0), (0, -2), (0, 2)))
    if not near:
        return None
    rough = sheet.scores(next(iter(near.values())))
    pool = sorted((i for i, s in enumerate(rough) if s >= _COARSE_START),
                  key=rough.__getitem__, reverse=True)[:_TOP * 3]
    if not pool:
        return None
    strip, offsets = _Strip(list(near.values())), list(near)
    best = []  # (คะแนน, ระยะเลื่อน, ไอคอน)
    for i in pool:
        scores = strip.scores(sheet.templates[i])
        s = max(scores)
        best.append((s, offsets[scores.index(s)], sheet.icons[i]))
    best.sort(key=lambda b: b[0], reverse=True)

    strips: dict[tuple[int, int], tuple[_Strip, list[tuple[int, int]]]] = {}
    out = []  # (คะแนน, key, แม่แบบ, ตำแหน่งที่เข้ากันที่สุด)
    for s, (cx, cy), icon in best[:_TOP]:
        if s < _COARSE_MIN:
            break
        if (cx, cy) not in strips:
            around = patches(CELL // FINE, [(cx + a, cy + b) for a in (-1, 0, 1) for b in (-1, 0, 1)])
            strips[cx, cy] = _Strip(list(around.values())), list(around)
        strip, offsets = strips[cx, cy]
        top, at, template = 0.0, (cx, cy), None
        # ของช่องเดียวลองสองแบบ: เลขจำนวนหลักเดียว / สองสามหลัก (เช่น 460) ซึ่งบังรูปกว้างกว่า
        for digits in ((9, 18) if shape == (1, 1) else (9,)):
            tried = icon.fine(digits).on(bg)
            if tried is None:
                continue
            scores = strip.scores(tried)
            s = max(scores)
            if s > top:
                top, at, template = s, offsets[scores.index(s)], tried
        if template is not None:
            out.append((top, icon.key, template, at))
    out.sort(key=lambda o: o[0], reverse=True)
    if not out:
        return None
    second = out[1][0] if len(out) > 1 else 0.0
    if out[0][0] < MIN_SCORE and (out[0][0] < CLEAR_SCORE or out[0][0] - second < CLEAR_GAP):
        return None
    top, key, template, at = out[0]
    rivals = [o for o in out[1:] if o[0] >= top - TIE_MARGIN]
    if not rivals:
        return top, (key,)
    patch = patches(CELL // FINE, [at])[at]
    return top, (key, *(o[1] for o in rivals if not _closer(patch, template, o[2])))


def match_grid(pixels: bytes, width: int, height: int, grid: Grid, library: IconLibrary) -> list[IconHit]:
    """จำของทุกชิ้นในตาราง. ช่องที่ไม่มั่นใจจะไม่อยู่ในผล (ไม่เดา)."""
    todo: dict[tuple[int, int], tuple[int, int, int]] = {}
    for j in range(grid.rows):
        for i in range(grid.cols):
            x, y = grid.cell(i, j)
            if x < 0 or y < 0 or x + CELL > width or y + CELL > height:
                continue
            bg = _background(pixels, width, x, y)
            if bg is not None:
                todo[i, j] = bg

    if not todo:
        return []

    # เผื่อขอบบนล่าง: ชั้นละเอียดเลื่อนได้ 3 พิกเซล + ระยะช่องที่วัดได้ไม่เป๊ะ CELL
    margin = 8
    bottom = round(grid.y + grid.rows * grid.pitch_y)
    view = _View(pixels, width, max(0, round(grid.y) - margin), min(height, bottom + margin))
    hits: list[IconHit] = []
    taken: set[tuple[int, int]] = set()

    def best_at(i: int, j: int) -> tuple[float, tuple[int, int], tuple[str, ...]] | None:
        """(คะแนน, ขนาดช่อง, keys) ของชิ้นที่เข้ากันที่สุด โดยมีช่อง (i, j) เป็นมุมซ้ายบน."""
        x, y = grid.cell(i, j)
        best = None
        for shape in library.by_shape:
            if i + shape[0] > grid.cols or j + shape[1] > grid.rows:
                continue
            covered = [(i + a, j + b) for a in range(shape[0]) for b in range(shape[1])]
            # ของชิ้นใหญ่อาจบังพื้นหลังจนบางช่องดูว่าง — ขอแค่ครึ่งหนึ่งที่เห็นพื้นหลัง
            tinted = [todo[c] for c in covered if c in todo]
            if len(tinted) * 2 < len(covered) or any(c in taken for c in covered):
                continue
            match = _match_at(view, x, y, shape, library.sheet(shape), tinted[0])
            if match is not None and (best is None or match[0] > best[0]):
                best = (match[0], shape, match[1])
        return best

    def take(i: int, j: int, found) -> None:
        score, (sw, sh), keys = found
        for a in range(sw):
            for b in range(sh):
                todo.pop((i + a, j + b), None)
                taken.add((i + a, j + b))
        keys = tuple(k for key in keys for k in library.same[key])
        hits.append(IconHit(*grid.cell(i, j), sw * CELL, sh * CELL, keys, score))

    for i, j in list(todo):
        if (i, j) in todo and (found := best_at(i, j)) is not None:  # ไม่อยู่ = ชิ้นก่อนครอบไปแล้ว
            take(i, j, found)

    # ของชิ้นใหญ่ที่รูปบังพื้นหลังช่องซ้ายบนมิด: ช่องนั้นดูว่าง จึงยังไม่เคยเป็นจุดเริ่ม.
    # ทำหลังรอบแรก จะได้ไม่แย่งช่องจากของที่จำได้แล้ว
    if todo:
        hidden = [(found, i, j) for j in range(grid.rows) for i in range(grid.cols)
                  if (i, j) not in todo and (i, j) not in taken
                  and (found := best_at(i, j)) is not None and found[0] >= HIDDEN_MIN_SCORE]
        for found, i, j in sorted(hidden, key=lambda h: h[0][0], reverse=True):
            _, (sw, sh), _ = found
            if not any((i + a, j + b) in taken for a in range(sw) for b in range(sh)):
                take(i, j, found)
    return hits
