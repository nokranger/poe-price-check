"""จำไอเทมจาก "รูปไอคอน" ในตาราง (Ritual, กระเป๋า, stash) — Python ล้วน ไม่แตะจอ/เน็ต.

ใช้กับหน้าต่างที่ไม่มีชื่อให้ OCR อ่าน. ทำงานบนภาพที่ย่อให้ 1 ช่อง = CELL พิกเซลแล้ว:
  1. find_grids   หาตารางช่อง จากเส้นคั่นที่ห่างเท่ากันทุก CELL พิกเซล
  2. match_grid   ช่องที่มีของ (พื้นหลังสี) -> เทียบกับรูปทุกตัวที่ขนาดช่องเท่ากัน

การเทียบทำสองชั้นให้เร็วพอโดยไม่ต้องพึ่ง numpy: ชั้นหยาบ 8x8 ต่อช่องคัดเหลือไม่กี่ตัว
แล้วชั้นละเอียด 16x16 ตัดสิน. คะแนน = normalized correlation รวมทุกช่องสี (1.0 = เหมือนเป๊ะ)
จึงทนความสว่างต่างกัน แต่ยังแยก omen ที่รูปทรงเดียวกันคนละสีได้.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import sqrt, sumprod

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

    __slots__ = ("key", "w", "h", "pixels", "coarse")

    def __init__(self, key: str, w: int, h: int, pixels: bytes, coarse: bytes | None = None) -> None:
        if len(pixels) != w * h * CELL * CELL * 4:
            raise ValueError(f"ขนาดไอคอนไม่ตรง: {key}")
        self.key, self.w, self.h, self.pixels = key, w, h, pixels
        small = coarse if coarse is not None else shrink(pixels, w * CELL, h * CELL, CELL // COARSE)
        self.coarse = _template(small, w, h, COARSE, _NAVY)


class IconLibrary:
    """ไอคอนทั้งหมด จัดกลุ่มตามขนาดช่อง."""

    def __init__(self, icons=()) -> None:
        self.by_shape: dict[tuple[int, int], list[IconTemplate]] = {}
        for icon in icons:
            self.by_shape.setdefault((icon.w, icon.h), []).append(icon)

    def __len__(self) -> int:
        return sum(map(len, self.by_shape.values()))


def shrink(pixels: bytes, w: int, h: int, step: int) -> bytes:
    """ย่อภาพ 4 channel ลง step เท่า (เฉลี่ยทั้งบล็อก)."""
    n = step * step
    stride = w * 4
    # planes[k] = แถวที่ k ของทุกบล็อกต่อกัน -> หยิบพิกเซลตำแหน่งเดียวกันของทุกบล็อกได้ด้วย slice เดียว
    planes = [b"".join(pixels[y * stride:(y + 1) * stride] for y in range(k, h, step)) for k in range(step)]
    out = bytearray((w // step) * (h // step) * 4)
    for c in range(4):
        out[c::4] = bytes([sum(block) // n for block in
                           zip(*[p[c + 4 * x::4 * step] for p in planes for x in range(step)])])
    return bytes(out)


def _template(pixels: bytes, w: int, h: int, cell: int, bg, digits: int = 9) -> tuple[list[float], list[float], float] | None:
    """เตรียม (แม่แบบ, น้ำหนัก, จำนวน) สำหรับ _score. แม่แบบ = ไอคอนวางบนพื้นหลัง bg,
    ลบค่าเฉลี่ยและทำให้ยาว 1 แล้ว; นอก mask เป็น 0. digits = ความกว้างที่เว้นให้เลขจำนวน (/32 ช่อง). คืน None ถ้ารูปใส/เรียบเกินจะเทียบ."""
    size = w * cell
    # ของที่ซ้อนได้ (ช่องเดียว) มีเลขจำนวนทับมุมซ้ายบน หรือขวาล่าง -> ไม่เอามาเทียบ
    stackable = w == h == 1
    tl_w, tl_h = cell * digits // 32, cell * 11 // 32
    # ขวาล่าง: เลข level / ตรา "จองไว้" ของ Ritual
    br_x, br_y = cell - cell * 17 // 32, cell - cell * 14 // 32
    values: list[float] = []
    weights: list[float] = []
    b0, g0, r0 = bg
    i = 0
    for y in range(h * cell):
        for x in range(size):
            a = pixels[i + 3]
            if a <= _ALPHA_MIN or (stackable and ((x < tl_w and y < tl_h) or (x >= br_x and y >= br_y))):
                values += (0.0, 0.0, 0.0)
                weights += (0.0, 0.0, 0.0)
            else:
                k = 1.0 - a / 255.0
                values += (pixels[i] + b0 * k, pixels[i + 1] + g0 * k, pixels[i + 2] + r0 * k)
                weights += (1.0, 1.0, 1.0)
            i += 4
    n = sum(weights)
    if n < 3 * cell * cell * 0.08:
        return None
    mean = sum(values) / n
    centred = [v - mean if m else 0.0 for v, m in zip(values, weights)]
    norm = sqrt(sumprod(centred, centred))
    if norm < 1e-6:
        return None
    return [v / norm for v in centred], weights, n


def _values(pixels: bytes) -> list[float]:
    """BGRA -> [b, g, r, b, g, r, …] เรียงแบบเดียวกับแม่แบบของ _template (alpha ไม่ได้ใช้เทียบ)."""
    bgr = bytearray(pixels)
    del bgr[3::4]
    return [float(v) for v in bgr]


def _score(patch: list[float], squares: list[float], template) -> float:
    """normalized correlation ระหว่างภาพกับแม่แบบ (เฉพาะพิกเซลใน mask)."""
    unit, weights, n = template
    total = sumprod(patch, weights)
    var = sumprod(squares, weights) - total * total / n
    return sumprod(patch, unit) / sqrt(var) if var > 1.0 else 0.0


# ---- หาตาราง ---------------------------------------------------------------


def _line_bits(rows: list[bytes], length: int) -> list[int]:
    """rows = แถวพิกเซลที่สุ่มมา. คืน bits[x] = จำนวนเต็มที่ byte ที่ i เป็น 1 ถ้าแถว i
    มีเส้นสว่างบาง ๆ ที่ตำแหน่ง x (±1 พิกเซล)."""
    flags = bytearray()
    for r in rows:
        flags += b"\0\0"
        flags += bytes([a + a - b - c > _LINE_CONTRAST for b, a, c in zip(r, r[2:], r[4:])])
        flags += b"\0\0"
    raw = [int.from_bytes(flags[x::length], "little") for x in range(length)]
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
                     # กลางช่องต้องไม่มีเส้น — ไม่งั้นคือลายรก ๆ ที่มีเส้นเต็มไปหมด ไม่ใช่ตาราง
                     if edges(x, y) == 4 and not edge(vert[x + CELL // 2], y)
                     and not edge(horz[y + CELL // 2], x)}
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


def _patch(pixels: bytes, width: int, x: int, y: int, w: int, h: int) -> bytes:
    return b"".join(pixels[((y + j) * width + x) * 4:((y + j) * width + x + w) * 4] for j in range(h))


def _closer(patch: list[float], a, b) -> bool:
    """ภาพเหมือนแม่แบบ a มากกว่า b "ชัดเจน" ไหม — ดูเฉพาะจุดที่สองรูปนี้ต่างกัน.
    rune/essence หลายตัวต่างกันแค่ลายเล็ก ๆ ตรงกลาง คะแนนรวมทั้งรูปจึงแทบเท่ากัน."""
    ua, ub = a[0], b[0]
    both = [i for i, (p, q) in enumerate(zip(a[1], b[1])) if p and q]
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

    diff = [abs(ua[i] - ub[i]) for i in both]
    cut = sorted(diff)[-max(30, n // 12)]
    ra, rb = residual(ua), residual(ub)
    pick = [k for k, d in enumerate(diff) if d >= cut]
    return sum(ra[k] for k in pick) < 0.6 * sum(rb[k] for k in pick)


def _match_at(pixels, width, height, x, y, shape, icons, bg, fine) -> tuple[float, tuple[str, ...]] | None:
    """(คะแนน, ไอคอนที่น่าจะใช่) ในตำแหน่งนี้; ได้หลายตัว = แยกไม่ออก. None = ไม่มีตัวไหนใช่.
    ลองเลื่อน ±2 พิกเซล เพราะขอบตารางหลังย่อภาพไม่ลงพิกเซลพอดี.
    fine = ไอคอนที่ย่อเป็นขนาด FINE แล้ว ใช้ซ้ำข้ามช่องในการสแกนครั้งเดียวกัน."""
    w, h = shape[0] * CELL, shape[1] * CELL

    def patch_at(dx: int, dy: int) -> bytes | None:
        if x + dx < 0 or y + dy < 0 or x + dx + w > width or y + dy + h > height:
            return None
        return _patch(pixels, width, x + dx, y + dy, w, h)

    # ชั้นหยาบ: ลองตรงกลางก่อนทั้งชุด แล้วเลื่อนเฉพาะตัวที่พอมีแวว (ลดงานไปราว 4 เท่า)
    best: dict[int, tuple[float, int, int]] = {}
    pool = [i for i, icon in enumerate(icons) if icon.coarse is not None]
    for dx, dy in ((0, 0), (-2, 0), (2, 0), (0, -2), (0, 2)):
        raw = patch_at(dx, dy)
        if raw is None:
            continue
        patch = _values(shrink(raw, w, h, CELL // COARSE))
        squares = [v * v for v in patch]
        for i in pool:
            s = _score(patch, squares, icons[i].coarse)
            if s > best.get(i, (-1.0, 0, 0))[0]:
                best[i] = (s, dx, dy)
        if (dx, dy) == (0, 0):
            pool = sorted((i for i in best if best[i][0] >= _COARSE_START),
                          key=lambda k: best[k][0], reverse=True)[:_TOP * 3]
            if not pool:
                return None

    cache: dict[tuple[int, int], tuple[list[float], list[float]]] = {}
    out = []  # (คะแนน, key, แม่แบบ, ตำแหน่งที่เข้ากันที่สุด)
    for i in sorted(best, key=lambda k: best[k][0], reverse=True)[:_TOP]:
        s, cx, cy = best[i]
        if s < _COARSE_MIN:
            break
        small = fine.get(icons[i].key)
        if small is None:
            small = fine[icons[i].key] = shrink(icons[i].pixels, w, h, CELL // FINE)
        top, at, template = 0.0, (cx, cy), None
        # ของช่องเดียวลองสองแบบ: เลขจำนวนหลักเดียว / สองสามหลัก (เช่น 460) ซึ่งบังรูปกว้างกว่า
        for digits in ((9, 18) if shape == (1, 1) else (9,)):
            tried = _template(small, *shape, FINE, bg, digits)
            if tried is None:
                continue
            for dx in (cx - 1, cx, cx + 1):
                for dy in (cy - 1, cy, cy + 1):
                    if (dx, dy) not in cache:
                        raw = patch_at(dx, dy)
                        if raw is None:
                            continue
                        vals = _values(shrink(raw, w, h, CELL // FINE))
                        cache[dx, dy] = (vals, [v * v for v in vals])
                    s = _score(*cache[dx, dy], tried)
                    if s > top:
                        top, at, template = s, (dx, dy), tried
        if template is not None:
            out.append((top, icons[i].key, template, at))
    out.sort(key=lambda o: o[0], reverse=True)
    if not out:
        return None
    second = out[1][0] if len(out) > 1 else 0.0
    if out[0][0] < MIN_SCORE and (out[0][0] < CLEAR_SCORE or out[0][0] - second < CLEAR_GAP):
        return None
    top, key, template, at = out[0]
    ties = [o[1] for o in out[1:]
            if o[0] >= top - TIE_MARGIN and not _closer(cache[at][0], template, o[2])]
    return top, (key, *ties)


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

    hits: list[IconHit] = []
    taken: set[tuple[int, int]] = set()
    fine: dict[str, bytes] = {}
    for i, j in list(todo):
        if (i, j) not in todo:
            continue  # ถูกของชิ้นใหญ่ก่อนหน้าครอบไปแล้ว
        x, y = grid.cell(i, j)
        best: tuple[float, tuple[int, int], tuple[str, ...]] | None = None
        for shape, icons in library.by_shape.items():
            covered = [(i + a, j + b) for a in range(shape[0]) for b in range(shape[1])]
            # ของชิ้นใหญ่อาจบังพื้นหลังจนบางช่องดูว่าง — ขอแค่เกินครึ่งที่เห็นพื้นหลัง
            if (i + shape[0] > grid.cols or j + shape[1] > grid.rows
                    or any(c in taken for c in covered)
                    or sum(c in todo for c in covered) * 2 < len(covered)):
                continue
            match = _match_at(pixels, width, height, x, y, shape, icons, todo[i, j], fine)
            if match is not None and (best is None or match[0] > best[0]):
                best = (match[0], shape, match[1])
        if best is None:
            continue
        score, (sw, sh), keys = best
        for a in range(sw):
            for b in range(sh):
                todo.pop((i + a, j + b), None)
                taken.add((i + a, j + b))
        hits.append(IconHit(x, y, sw * CELL, sh * CELL, keys, score))
    return hits
