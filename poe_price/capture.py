"""จับภาพหน้าจอ (บางส่วนหรือทั้งจอ) ด้วย ctypes ล้วน — ไม่มี dependency.

เรียก GDI ของ Windows ตรง ๆ (BitBlt + GetDIBits) ได้ pixel แบบ BGRA 32-bit
แล้วห่อเป็นไฟล์ BMP ในหน่วยความจำ เพื่อส่งต่อให้ OCR engine ถอดข้อความ.
"""

from __future__ import annotations

import ctypes
import struct
from ctypes import wintypes
from dataclasses import dataclass

_user32 = ctypes.windll.user32
_gdi32 = ctypes.windll.gdi32

_SRCCOPY = 0x00CC0020
_GAME_CLASS = "POEWindowClass"  # ชื่อ class หน้าต่างของ client PoE
_DIB_RGB_COLORS = 0
_BI_RGB = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


# argtypes ที่ถูกต้องสำคัญมากบน 64-bit (handle เป็น pointer ไม่ใช่ int 32-bit)
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
_gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.BitBlt.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
]
_gdi32.GetDIBits.argtypes = [
    wintypes.HDC, wintypes.HBITMAP, ctypes.c_uint, ctypes.c_uint,
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
]
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteDC.argtypes = [wintypes.HDC]
_user32.GetDC.restype = wintypes.HDC
_user32.GetDC.argtypes = [wintypes.HWND]
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_user32.GetSystemMetrics.argtypes = [ctypes.c_int]
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_user32.FindWindowW.restype = wintypes.HWND
_user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
_user32.IsIconic.argtypes = [wintypes.HWND]
_user32.MonitorFromWindow.restype = wintypes.HMONITOR
_user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


_user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
_MONITOR_DEFAULTTOPRIMARY = 1
_MONITOR_DEFAULTTONEAREST = 2


def set_dpi_aware() -> None:
    """บอก Windows ว่าโปรแกรมรู้เรื่อง DPI เอง เพื่อให้พิกัด/ขนาดที่จับ ตรงกับ
    pixel จริงบนจอ scale สูง (ไม่งั้นภาพจะถูก OS ย่อ/ขยายให้เพี้ยน)."""
    try:
        # PER_MONITOR_AWARE_V2 = -4 (Windows 10 1703+)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


@dataclass(frozen=True, slots=True)
class Monitor:
    """จอหนึ่งจอ: ตำแหน่งบนเดสก์ท็อปรวม (จอที่อยู่ซ้าย/บนจอหลัก พิกัดติดลบได้) + ขนาด + DPI."""

    left: int
    top: int
    width: int
    height: int
    dpi: int = 96


@dataclass(frozen=True, slots=True)
class Capture:
    """ภาพที่จับได้: pixel BGRA ดิบ + ขนาด."""

    pixels: bytes  # BGRA top-down, len == width*height*4
    width: int
    height: int

    def to_bmp(self) -> bytes:
        """ห่อเป็นไฟล์ BMP (top-down 32bpp) สำหรับป้อน OCR decoder."""
        offset = 14 + 40  # file header + info header
        info = struct.pack(
            "<IiiHHIIiiII",
            40, self.width, -self.height, 1, 32, _BI_RGB,
            len(self.pixels), 0, 0, 0, 0,
        )
        file_header = struct.pack("<2sIHHI", b"BM", offset + len(self.pixels), 0, 0, offset)
        return file_header + info + self.pixels


def capture_region(left: int, top: int, width: int, height: int) -> Capture:
    """จับภาพสี่เหลี่ยม (left, top, width, height) จากเดสก์ท็อป."""
    if width <= 0 or height <= 0:
        raise ValueError(f"ขนาดจับภาพไม่ถูกต้อง: {width}x{height}")

    screen_dc = _user32.GetDC(None)
    mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
    bitmap = _gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    old = _gdi32.SelectObject(mem_dc, bitmap)
    try:
        _gdi32.BitBlt(mem_dc, 0, 0, width, height, screen_dc, left, top, _SRCCOPY)

        info = _BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height  # ลบ = top-down เรียง pixel เหมือนภาพปกติ
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = _BI_RGB

        buf = (ctypes.c_char * (width * height * 4))()
        scanned = _gdi32.GetDIBits(
            mem_dc, bitmap, 0, height, buf, ctypes.byref(info), _DIB_RGB_COLORS
        )
        if scanned == 0:
            raise OSError("GetDIBits ล้มเหลว (จับภาพหน้าจอไม่ได้)")
        return Capture(bytes(buf), width, height)
    finally:
        _gdi32.SelectObject(mem_dc, old)
        _gdi32.DeleteObject(bitmap)
        _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(None, screen_dc)


def foreground_window_rect() -> tuple[int, int, int, int] | None:
    """พื้นที่ (left, top, width, height) ของหน้าต่างที่อยู่หน้าสุด ไม่รวมกรอบ/แถบชื่อ.
    ถามแค่ "ตำแหน่ง" จาก Windows — ไม่ได้เปิดหรืออ่านโปรเซสเกม."""
    hwnd = _user32.GetForegroundWindow()
    rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
    if (not hwnd or not _user32.GetClientRect(hwnd, ctypes.byref(rect))
            or not _user32.ClientToScreen(hwnd, ctypes.byref(origin))
            or rect.right <= 0 or rect.bottom <= 0):
        return None
    return origin.x, origin.y, rect.right, rect.bottom


def game_in_foreground() -> bool:
    """หน้าต่างหน้าสุดคือเกมไหม. ดูจากชื่อ class ของหน้าต่าง ไม่ใช่ชื่อหน้าต่าง
    (แท็บเบราว์เซอร์มีคำว่า "Path of Exile 2" ในชื่อได้) และไม่ได้เปิดโปรเซสเกม."""
    hwnd = _user32.GetForegroundWindow()
    name = ctypes.create_unicode_buffer(64)
    return bool(hwnd and _user32.GetClassNameW(hwnd, name, len(name))) and name.value == _GAME_CLASS


def _game_hwnd() -> int | None:
    """หน้าต่างเกม: ตัวที่อยู่หน้าสุดก่อน (เผื่อเปิด PoE1/PoE2 พร้อมกัน) ไม่งั้นหาจากชื่อ class.
    ไม่เจอเลย (เช่นเล่นผ่าน cloud gaming) = หน้าต่างที่อยู่หน้าสุด. None = ย่ออยู่/ไม่มีหน้าต่าง."""
    front = _user32.GetForegroundWindow()
    hwnd = front if game_in_foreground() else (_user32.FindWindowW(_GAME_CLASS, None) or front)
    return hwnd if hwnd and not _user32.IsIconic(hwnd) else None


def game_monitor() -> Monitor:
    """จอที่เกมอยู่ (คร่อมสองจอ = จอที่กินพื้นที่มากกว่า). หาหน้าต่างไม่ได้ = จอหลัก."""
    hwnd = _game_hwnd()
    handle = _user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST if hwnd else _MONITOR_DEFAULTTOPRIMARY)
    info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
    if not _user32.GetMonitorInfoW(handle, ctypes.byref(info)):
        return Monitor(0, 0, _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1))
    dpi_x, dpi_y = wintypes.UINT(96), wintypes.UINT(96)
    try:
        ctypes.windll.shcore.GetDpiForMonitor(wintypes.HMONITOR(handle), 0,
                                              ctypes.byref(dpi_x), ctypes.byref(dpi_y))
    except (OSError, AttributeError):
        pass  # ไม่มี shcore = ใช้ 96
    r = info.rcMonitor
    return Monitor(r.left, r.top, r.right - r.left, r.bottom - r.top, dpi_y.value or 96)


def capture_screen(monitor: Monitor | None = None) -> Capture:
    """จับภาพทั้งจอ (ไม่ระบุ = จอที่เกมอยู่)."""
    m = monitor or game_monitor()
    return capture_region(m.left, m.top, m.width, m.height)
