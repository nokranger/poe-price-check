"""โหลดรูปไอคอนไอเทม + เก็บไว้ในเครื่อง + ถอดรหัสรูป/ย่อภาพด้วย Windows (winrt).

ลิงก์รูปมากับข้อมูลราคาของ poe.ninja อยู่แล้ว (PriceEntry.icon). โหลดเฉพาะเมื่อผู้ใช้กดปุ่ม
จำรูปครั้งแรก และจากสองที่นี้เท่านั้น (ดู SECURITY.md):
  assets.poe.ninja   รูปของ currency / omen / rune ฯลฯ
  web.poecdn.com     รูปยูนีค (เซิร์ฟเวอร์รูปของ GGG)

เก็บเป็นพิกเซลที่ย่อแล้วใน %LOCALAPPDATA%\\PoePriceHelper\\icons — รอบถัดไปไม่ต้องโหลดซ้ำ.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from . import __version__
from .capture import Capture
from .icon_match import CELL, COARSE, IconLibrary, IconTemplate

ICON_HOSTS = frozenset({"assets.poe.ninja", "web.poecdn.com"})
_USER_AGENT = f"PoePriceCheck/{__version__} (+https://github.com/nokranger/poe-price-check)"
_MAX_BYTES = 2_000_000  # รูปจริงใหญ่สุดไม่กี่สิบ KB
_WORKERS = 6


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """ไม่ตาม redirect — กันถูกพาไป host อื่นนอกจากที่อนุญาต."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def allowed(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc in ICON_HOSTS


def download(url: str, timeout: float = 20.0) -> bytes:
    if not allowed(url):
        raise ValueError(f"ไม่โหลดรูปจาก host นอกรายชื่อ: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with _opener.open(req, timeout=timeout) as resp:
        data = resp.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError(f"รูปใหญ่ผิดปกติ: {url}")
    return data


def cell_shape(width: int, height: int) -> tuple[int, int]:
    """ขนาดรูป -> จำนวนช่องที่ของชิ้นนั้นกิน. รูปยูนีค = 47px ต่อช่อง,
    รูปของอื่น ๆ = ~106px ต่อช่อง (มีตัวแปลกขนาด 80x80 = ช่องเดียว)."""
    unit = 47 if width % 47 <= 1 and height % 47 <= 1 else 106
    return max(1, round(width / unit)), max(1, round(height / unit))


# ---- winrt -----------------------------------------------------------------


async def _open(data: bytes):
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(data)
    await writer.store_async()
    writer.detach_stream()
    stream.seek(0)
    return await BitmapDecoder.create_async(stream)


async def _pixels(decoder, width: int, height: int) -> bytes:
    """พิกเซล BGRA (premultiplied) ที่ย่อ/ขยายเป็นขนาดที่ขอ."""
    from winrt.windows.graphics.imaging import (
        BitmapAlphaMode,
        BitmapInterpolationMode,
        BitmapPixelFormat,
        BitmapTransform,
        ColorManagementMode,
        ExifOrientationMode,
    )

    t = BitmapTransform()
    t.scaled_width, t.scaled_height = width, height
    t.interpolation_mode = BitmapInterpolationMode.FANT
    data = await decoder.get_pixel_data_transformed_async(
        BitmapPixelFormat.BGRA8, BitmapAlphaMode.PREMULTIPLIED, t,
        ExifOrientationMode.IGNORE_EXIF_ORIENTATION, ColorManagementMode.DO_NOT_COLOR_MANAGE,
    )
    return bytes(data.detach_pixel_data())


def resize_capture(cap: Capture, scale: float) -> Capture:
    """ย่อภาพหน้าจอ (ให้หนึ่งช่องในเกม = CELL พิกเซล)."""
    w, h = max(1, round(cap.width * scale)), max(1, round(cap.height * scale))

    async def run() -> bytes:
        return await _pixels(await _open(cap.to_bmp()), w, h)

    return Capture(asyncio.run(run()), w, h)


def decode_icon(data: bytes) -> bytes:
    """ไฟล์รูป (png/webp) -> รูปแบบไฟล์ cache:
    [w ช่อง][h ช่อง] + พิกเซลขนาด CELL ต่อช่อง + พิกเซลขนาด COARSE ต่อช่อง."""

    async def run() -> bytes:
        decoder = await _open(data)
        w, h = cell_shape(decoder.pixel_width, decoder.pixel_height)
        return (bytes((w, h)) + await _pixels(decoder, w * CELL, h * CELL)
                + await _pixels(decoder, w * COARSE, h * COARSE))

    return asyncio.run(run())


# ---- คลังไอคอน --------------------------------------------------------------


class IconStore:
    """คลังไอคอนบนดิสก์ + ในหน่วยความจำ. load() เรียกจาก worker thread."""

    def __init__(self, folder: str, fetch=download, decode=decode_icon) -> None:
        self.folder = folder
        self._fetch = fetch
        self._decode = decode
        self._templates: dict[str, IconTemplate] = {}
        self.failed = 0  # จำนวนรูปที่ยังไม่ได้ในรอบล่าสุด

    def _path(self, url: str) -> str:
        return os.path.join(self.folder, hashlib.sha1(url.encode()).hexdigest() + ".bgra")

    def load(self, urls, on_progress=None) -> IconLibrary:
        """คืนคลังของ urls ที่ขอ. รูปไหนโหลดไม่ได้ข้ามไป (ลองใหม่รอบหน้า)."""
        os.makedirs(self.folder, exist_ok=True)
        wanted = [u for u in dict.fromkeys(urls) if allowed(u)]
        missing = [u for u in wanted if u not in self._templates and not self._read(u)]
        self.failed = 0
        if missing:
            with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
                for n, ok in enumerate(pool.map(self._download, missing), start=1):
                    self.failed += not ok
                    if on_progress is not None and (n % 25 == 0 or n == len(missing)):
                        on_progress(n, len(missing))
            for url in missing:
                self._read(url)
        return IconLibrary(self._templates[u] for u in wanted if u in self._templates)

    def _read(self, url: str) -> bool:
        try:
            with open(self._path(url), "rb") as f:
                data = f.read()
            w, h = data[0], data[1]
            fine, small = w * h * CELL * CELL * 4, w * h * COARSE * COARSE * 4
            if len(data) != 2 + fine + small:
                return False
            self._templates[url] = IconTemplate(url, w, h, data[2:2 + fine], data[2 + fine:])
            return True
        except (OSError, IndexError, ValueError):
            return False  # ยังไม่มี / ไฟล์ขาด -> โหลดใหม่

    def _download(self, url: str) -> bool:
        path = self._path(url)
        temp = path + ".tmp"
        try:
            data = self._decode(self._fetch(url))
            with open(temp, "wb") as f:
                f.write(data)
            os.replace(temp, path)
            return True
        except Exception as exc:  # รูปเดียวพังไม่ควรล้มทั้งชุด
            print(f"[icons] {url}: {exc!r}")
            return False
