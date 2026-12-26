"""ตัวโปรแกรมหลัก — overlay เช็คราคา PoE2 แบบครบวงจร.

ผูกทุกชิ้นเข้าด้วยกัน:
  - PriceRepository  : ดึง/รีเฟรชราคาเบื้องหลัง
  - HotkeyListener   : F9 แสดง/ซ่อนราคา, F7 จำรูปในตาราง, F6 สลับหน่วยเงิน, F8 ตั้งค่า, Ctrl+Alt+Q ออก
  - one-shot scan    : กด F5 = จับภาพ -> OCR -> จับคู่ราคา "ครั้งเดียว" แล้วค้างไว้ (ไม่วน = ไม่กะพริบ)
  - จำรูป (icon_scan)  : กด F7 = จับภาพ -> จำไอคอนในช่อง Ritual/กระเป๋า/stash -> ราคาในแต่ละช่อง
  - Overlay (Tk)     : วาดราคาข้างขวาของแต่ละชิ้น

threading: Tk อยู่ main thread เท่านั้น. hotkey/worker thread สื่อสารกลับ Tk
ผ่าน queue ที่ Tk คอยอ่านด้วย root.after — กัน race และไม่แตะ Tk ข้าม thread.

ความปลอดภัย: โปรแกรมแค่จับ "ภาพหน้าจอ" + อ่าน clipboard หลังผู้เล่นกด Ctrl+C เอง +
คุยกับ poe.ninja ผ่าน HTTPS (และเว็บเทรด GGG เฉพาะเมื่อผู้ใช้เปิดเอง).
ไม่อ่าน/เขียนหน่วยความจำเกม ไม่ยิงคีย์/คลิกเข้าเกม ไม่ดักแพ็กเก็ต. ดู SECURITY.md
"""

from __future__ import annotations

import queue
import threading
import time

from .config import AppConfig
from .hotkeys import MOD_ALT, MOD_CONTROL, HotkeyListener, key_name_to_vk
from .overlay import Overlay, OverlayItem

# id ปุ่มลัด
_HK_TOGGLE = 1
_HK_QUIT = 3
_HK_CURRENCY = 4
_HK_SETTINGS = 5
_HK_ICONS = 6
_VK_Q = 0x51
_VK_F8 = 0x77

# ลำดับหน่วยเงินที่สลับด้วยปุ่ม currency
_CURRENCIES = ("divine", "exalted", "chaos")

_POPUP_SECONDS = 15  # ป้าย Ctrl+C หายเองใน
_STATUS_SECONDS = 10  # ข้อความสถานะหายเองใน (จอว่าง = ซ่อนหน้าต่าง overlay ไม่กิน GPU)
_NOTICE_SECONDS = 30  # ข้อความที่ผู้ใช้ต้องได้เห็น (พร้อม / คำเตือน / เปลี่ยนลีก) — เผื่อเวลาสลับจอเข้าเกม
_NOTICES = ("พร้อม!", "⚠", "ลีก ")
_ICON_KEEP_SECONDS = 180  # ไม่ได้กดจำรูปนานเท่านี้ = คืน RAM ของคลังไอคอน (~40 MB, โหลดใหม่ <1 วิ)


class App:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        from .capture import game_monitor, set_dpi_aware
        from .repository import PriceRepository

        # สำคัญ: ตั้ง DPI aware "ก่อน" สร้าง Tk เสมอ ไม่งั้นบนจอ scale != 100%
        # พิกัด calibration/capture/overlay จะไม่ตรงกัน
        set_dpi_aware()
        self.repo = PriceRepository(league=config.league)
        self.overlay = Overlay(game_monitor(), alpha=config.window_alpha, text_scale=config.text_scale)
        self.queue: queue.Queue = queue.Queue()
        self._engine = None
        self._hotkeys: HotkeyListener | None = None
        self._running = True
        self._showing = False       # กำลังโชว์ราคาค้างอยู่ไหม (one-shot toggle)
        self._busy = False          # กำลังสแกนอยู่ (กันกดซ้อน)
        self._last_rows = None       # ผลสแกนล่าสุด (re-render ตอนสลับหน่วยเงินโดยไม่ต้องสแกนใหม่)
        self._icon_rows = None       # ผลจำรูปล่าสุดที่โชว์อยู่ (None = ไม่ได้โชว์)
        self._icon_store = None      # IconStore (สร้างตอนกดปุ่มจำรูป, ทิ้งเมื่อไม่ได้ใช้สักพัก)
        self._icon_timer = None      # after-id ของการทิ้ง _icon_store
        self._status_timer = None    # after-id ของการซ่อนข้อความสถานะ
        self._leagues: list[str] | None = None  # รายชื่อลีกจาก poe.ninja (None = ยังดึงไม่ได้ -> ใช้ fallback)
        # โหมด Ctrl+C: เลขลำดับ clipboard ล่าสุด (None = ยังไม่เริ่ม -> ไม่ตีราคาของที่ค้างอยู่ก่อนเปิด)
        self._clip_seq: int | None = None
        self._popup: dict | None = None   # ป้ายราคาของชิ้นที่ก๊อปล่าสุด {quote, trade, pos}
        self._popup_token = 0             # กันผลเทรดที่มาช้าไปทับป้ายของชิ้นใหม่
        self._settings_win = None         # หน้าตั้งค่าที่เปิดอยู่ (กันเปิดซ้อน)
        self._settings_event = None       # สัญญาณจากการเปิดโปรแกรมซ้ำ = ขอเปิดหน้าตั้งค่า
        self._hide_timer = None           # after-id ของการซ่อนอัตโนมัติ (ใช้ร่วมกันทุกโหมด)
        self._trade = None                # TradeClient (สร้างตอนใช้ครั้งแรก)
        self._no_prices = False           # บอกผู้ใช้ไปแล้วว่าดึงราคาไม่ได้ -> ได้เมื่อไหร่ต้องบอกอีกที
        # repo.league อาจถูก worker (_sync_leagues) เปลี่ยนตอนย้ายลีกอัตโนมัติ — ส่วน config
        # ต้องแก้/บันทึกบน Tk thread เท่านั้น ผ่าน queue ("league_switched")

    # ---- lifecycle ---------------------------------------------------------

    def run(self, open_settings: bool = False) -> None:
        self._start_hotkeys()
        self.repo.on_update(self._on_prices)
        # ดึงราคาครั้งแรกแบบ background (ไม่บล็อกหน้าจอ) + บอกสถานะจริงว่าได้/ไม่ได้
        # เดิมดึงแบบบล็อกก่อนเปิดจอ + ขึ้น "พร้อม" เสมอ ทำให้ถ้าดึงพลาดผู้ใช้ไม่รู้ ต้องไปกด refresh เอง
        self._status(f"กำลังดึงราคาครั้งแรก ({self.config.league})… รอสักครู่")
        self.overlay.root.after(50, self._poll)
        self.overlay.root.after(300, self._poll_clipboard)
        self.overlay.root.after(150, lambda: threading.Thread(target=self._initial_fetch, daemon=True).start())
        if open_settings:
            self.overlay.root.after(400, self._open_settings)
        self.overlay.root.mainloop()

    def _initial_fetch(self) -> None:
        """เช็คลีก (ย้ายให้ถ้าลีกเดิมจบแล้ว) -> ดึงราคาครั้งแรก + ตั้ง auto-refresh ตามรอบใน config.
        ต้องโพสต์สถานะสุดท้ายเสมอ ไม่งั้นจอค้างที่ "กำลังดึงราคาครั้งแรก…"."""
        switched_from = self._sync_leagues()
        try:
            self.repo.start_auto_refresh(self.config.refresh_minutes * 60)
        except Exception as exc:
            print(f"[initial fetch] {exc!r}")
        self._no_prices = self.repo.item_count == 0
        self.queue.put(("status", self._ready_text(switched_from)))

    def _on_prices(self, _snapshot) -> None:
        """รอบก่อนดึงไม่ได้ แล้วลองใหม่เองจนได้ -> เปลี่ยนสถานะบนจอ (รันบน background thread)."""
        if self._no_prices and self.repo.item_count > 0:
            self._no_prices = False
            self.queue.put(("status", self._ready_text(None)))

    def _sync_leagues(self) -> str | None:
        """ดึงรายชื่อลีกไปเติมดรอปดาวน์ + ถ้าลีกที่ตั้งไว้จบแล้ว ย้ายไปลีกปัจจุบันประเภทเดียวกัน.
        คืนชื่อลีกเดิมถ้ามีการย้าย. รันบน background thread; พลาดได้ไม่เป็นไร (ใช้ลีกเดิมต่อ)."""
        from .client import fetch_league_index

        try:
            index = fetch_league_index()
        except Exception as exc:
            print(f"[leagues] {exc}")
            return None
        self.queue.put(("leagues", index.names))
        old = self.repo.league
        new = index.successor(old)
        # ผู้ใช้อาจเพิ่งเลือกลีกอื่นใน Settings — ย้ายเฉพาะเมื่อยังใช้ลีกเดิมอยู่
        if new is None or not self.repo.switch_league(old, new):
            return None
        self.queue.put(("league_switched", (old, new)))
        return old

    def _ready_text(self, switched_from: str | None) -> str:
        c = self.config
        league = self.repo.league
        n = self.repo.item_count
        if n > 0:
            text = (f"พร้อม! ได้ราคา {n} รายการ (ลีก {league}) — {c.toggle_key} แสดง/ซ่อน · "
                    f"{c.currency_key} หน่วยเงิน · {c.settings_key} ตั้งค่า")
        else:
            text = (f"⚠ ดึงราคาลีก {league} ไม่ได้ (เช็คเน็ต/ชื่อลีก) — จะลองใหม่ให้เอง "
                    f"หรือกด {c.settings_key} → 'ดึงราคาใหม่ตอนนี้'")
        if switched_from:
            text = f"ลีก {switched_from} จบแล้ว → เปลี่ยนเป็น {league} ให้อัตโนมัติ · {text}"
        # ต้องพ่วงคำเตือนปุ่มไว้ด้วย ไม่งั้น "พร้อม!" ทับคำเตือนหายไปก่อนผู้ใช้ทันเห็น
        warning = self._hotkey_warning()
        return f"⚠ {warning} · {text}" if warning else text

    def _start_hotkeys(self) -> None:
        """สร้าง+เริ่ม HotkeyListener จากปุ่มใน config (เรียกซ้ำได้ตอนเปลี่ยนปุ่ม)."""
        if self._hotkeys is not None:
            self._hotkeys.stop()
            self._hotkeys.join(timeout=1.5)  # รอให้ตัวเก่าปล่อยปุ่มก่อน กันชนกับปุ่มเดิม
        c = self.config
        # ลงทะเบียน "ทางออกฉุกเฉิน" (เปิด Settings, ออก = Ctrl+Alt+Q) ก่อนเสมอ —
        # ถ้าปุ่มอื่นใน config ชนปุ่ม Settings ตัวที่ลงก่อนจะชนะ -> ยังเปิด Settings ไปแก้ได้
        self._hotkeys = HotkeyListener({
            _HK_SETTINGS: (0, key_name_to_vk(c.settings_key, _VK_F8), lambda: self.queue.put(("settings", None))),
            _HK_QUIT: (MOD_CONTROL | MOD_ALT, _VK_Q, lambda: self.queue.put(("quit", None))),
            _HK_TOGGLE: (0, key_name_to_vk(c.toggle_key, 0x78),
                         lambda: self.queue.put(("toggle", None))),
            _HK_CURRENCY: (0, key_name_to_vk(c.currency_key, 0x75),
                           lambda: self.queue.put(("currency", None))),
            _HK_ICONS: (0, key_name_to_vk(c.icon_key, 0x76),
                        lambda: self.queue.put(("icons", None))),
        })
        self._hotkeys.start()
        # ถ้าจองปุ่มไหนไม่ได้ (โปรแกรมอื่นจองไว้) เตือนผู้ใช้ แทนที่จะเงียบแล้วปุ่มตาย
        self.overlay.root.after(900, self._warn_failed_hotkeys)

    def _warn_failed_hotkeys(self) -> None:
        warning = self._hotkey_warning()
        if warning:
            self._status(f"⚠ {warning}")

    def _hotkey_warning(self) -> str:
        """ข้อความบอกปุ่มที่จองไม่ได้ ("" = จองได้ครบ)."""
        hk = self._hotkeys
        if hk is None or not hk.wait_ready(0):
            return ""
        names = {
            _HK_TOGGLE: self.config.toggle_key, _HK_CURRENCY: self.config.currency_key,
            _HK_ICONS: self.config.icon_key, _HK_SETTINGS: self.config.settings_key, _HK_QUIT: "Ctrl+Alt+Q",
        }
        bad = [names.get(i, str(i)) for i in sorted(hk.failed)]
        if not bad:
            return ""
        return ("ปุ่มลัดถูกโปรแกรมอื่นใช้อยู่: " + ", ".join(bad)
                + " — เปิดไฟล์ Settings ในโฟลเดอร์โปรแกรม แล้วเปลี่ยนปุ่ม")

    def stop(self) -> None:
        self._running = False
        self.repo.stop()
        if self._hotkeys:
            self._hotkeys.stop()
            # รอให้ thread ปุ่มลัด "ถอนทะเบียนปุ่ม (UnregisterHotKey)" ให้เสร็จก่อน —
            # ไม่งั้นปุ่ม global อาจค้างถูกจองไว้ ทำให้เปิดรอบหน้าจองปุ่มไม่ได้/ปิดไม่ได้
            self._hotkeys.join(timeout=1.5)
        self.overlay.destroy()

    # ---- queue pump (รันบน Tk thread) -------------------------------------

    def _poll(self) -> None:
        """อ่าน queue ทุก 50ms. พังแล้วต้องไม่หยุดวน — ปุ่มลัดทุกปุ่มรวมถึง Ctrl+Alt+Q เข้าทางนี้."""
        try:
            while self._running:
                try:
                    action, payload = self.queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle(action, payload)
                except Exception as exc:
                    print(f"[poll] {action}: {exc!r}")
            if self._running and _settings_requested(self._settings_event):
                self._open_settings()
        except Exception as exc:
            print(f"[poll] {exc!r}")
        finally:
            if self._running:
                self.overlay.root.after(50, self._poll)

    def _handle(self, action: str, payload) -> None:
        if action == "toggle":
            self._toggle()
        elif action == "icons":
            self._toggle_icons()
        elif action == "show_icons":
            self._busy = False
            self._release_icons_later()
            self._show_icons(*payload)
        elif action == "currency":
            self._cycle_currency()
        elif action == "settings":
            self._open_settings()
        elif action == "quit":
            self.stop()
        elif action == "show":
            # ผลสแกนกลับมาแล้ว — วาดค้างไว้ (one-shot ไม่วน = ไม่กะพริบเลย)
            self._busy = False
            self._popup = None
            self._icon_rows = None
            self._last_rows = payload
            self._render_rows()
            self._showing = True
        elif action == "status":
            if not self._showing and not self._busy:
                self._follow_game()  # เปิดโปรแกรมก่อนเกม = เพิ่งรู้ตอนนี้ว่าเกมอยู่จอไหน
            self._status(payload)
        elif action == "refreshed":
            text, ok = payload
            self._status(text)
            win = self._settings_win
            if win is not None and win.winfo_exists():
                win.refresh_done(text, ok)
        elif action == "leagues":
            self._leagues = payload
        elif action == "trade":
            token, result = payload
            if self._popup is not None and token == self._popup_token:
                self._popup["trade"] = result
                self._render_popup()
        elif action == "league_switched":
            old, new = payload
            if self._showing:
                self._hide_all()  # ราคาที่โชว์อยู่เป็นของลีกเก่า
            if self.config.league == old:  # ผู้ใช้ไม่ได้เปลี่ยนลีกเองระหว่างนั้น
                self.config.league = new
                self._save_config()

    def _save_config(self) -> None:
        """บันทึก config. เขียนไฟล์ไม่ได้ก็ใช้ค่าใหม่ต่อไปในรอบนี้ได้ แค่บอกผู้ใช้."""
        try:
            self.config.save()
        except OSError as exc:
            print(f"[config] {exc!r}")
            self.queue.put(("status", f"⚠ บันทึกการตั้งค่าลงไฟล์ไม่ได้: {exc}"))

    # ---- actions -----------------------------------------------------------

    def _toggle(self) -> None:
        # toggle one-shot: โชว์อยู่ -> ซ่อน. ไม่งั้น -> สแกนทั้งจอ "ครั้งเดียว" แล้วค้างไว้ (ไม่วน = ไม่กะพริบ)
        if self._showing:
            self._hide_all()
            self._status(f"ซ่อนแล้ว ({self.config.currency}) — {self.config.toggle_key} แสดงราคา")
            return
        if self._busy:
            return
        self._busy = True
        monitor = self._follow_game()
        self._status("กำลังอ่าน…")
        threading.Thread(target=self._scan_once, args=(monitor,), daemon=True).start()

    def _follow_game(self):
        """ย้าย overlay ไปจอที่เกมอยู่ตอนนี้ แล้วคืนจอนั้น (ให้จับภาพจอเดียวกับที่จะวาด)."""
        from .capture import game_monitor

        monitor = game_monitor()
        self.overlay.move_to(monitor)
        return monitor

    def _toggle_icons(self) -> None:
        """ปุ่มจำรูป: โชว์ผลจำรูปอยู่ -> ซ่อน. ไม่งั้นจำรูปใหม่หนึ่งครั้ง."""
        if self._busy:
            return
        showing_icons = self._icon_rows is not None
        # ล้างป้ายเดิมก่อนเสมอ ไม่งั้นป้ายของเราเองจะติดไปในภาพที่จับ
        self._hide_all()
        if showing_icons:
            self._status(f"ซ่อนแล้ว ({self.config.currency}) — {self.config.icon_key} จำรูปใหม่")
            return
        self._busy = True
        monitor = self._follow_game()
        self._status("กำลังจำรูป…")
        # รอให้จอวาดใหม่โดยไม่มีป้ายเดิมก่อนค่อยจับภาพ
        self.overlay.root.after(80, lambda: threading.Thread(
            target=self._icon_scan_once, args=(monitor,), daemon=True).start())

    def _release_icons_later(self) -> None:
        """นับเวลาทิ้งคลังไอคอนใหม่ทุกครั้งที่จำรูปเสร็จ."""
        if self._icon_timer is not None:
            self.overlay.root.after_cancel(self._icon_timer)
        self._icon_timer = self.overlay.root.after(_ICON_KEEP_SECONDS * 1000, self._release_icons)

    def _release_icons(self) -> None:
        self._icon_timer = None
        if self._busy:
            self._release_icons_later()
        else:
            self._icon_store = None

    def _hide_all(self) -> None:
        """ล้างป้ายทุกแบบออกจากจอ + ยกเลิกตัวจับเวลา."""
        self._cancel_hide()
        self.overlay.clear()
        self._showing = False
        self._popup = None
        self._icon_rows = None

    def _cancel_hide(self) -> None:
        if self._hide_timer is not None:
            self.overlay.root.after_cancel(self._hide_timer)
            self._hide_timer = None

    def _hide_after(self, seconds: int) -> None:
        """ซ่อนเองเมื่อครบเวลา (0 = ไม่ซ่อน). วาดใหม่ทุกครั้ง (เช่น F6 สลับหน่วย) = เริ่มนับใหม่."""
        self._cancel_hide()
        if seconds > 0:
            self._hide_timer = self.overlay.root.after(seconds * 1000, self._hide_all)

    def _hide_hint(self) -> str:
        """ข้อความต่อท้ายปุ่มซ่อนในบรรทัดสถานะ."""
        return f" (หายเองใน {self.config.auto_hide} วิ)" if self.config.auto_hide > 0 else ""

    def _cycle_currency(self) -> None:
        cur = self.config.currency if self.config.currency in _CURRENCIES else "divine"
        self.config.currency = _CURRENCIES[(_CURRENCIES.index(cur) + 1) % len(_CURRENCIES)]
        self._save_config()
        if self._popup is not None:
            self._render_popup()
        elif self._icon_rows is not None:
            self._render_icons()
        elif self._showing and self._last_rows is not None:
            self._render_rows()  # วาดใหม่จากผลเดิม ไม่ต้องสแกนใหม่
        self._status(f"หน่วยเงิน: {self.config.currency} — {self.config.currency_key} สลับ")

    # ---- settings ----------------------------------------------------------

    def _open_settings(self) -> None:
        from .settings import open_settings

        win = self._settings_win
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_force()
            return
        self._settings_win = open_settings(self.overlay.root, self.config, self._apply_settings,
                      self._refresh_now, lambda: self.queue.put(("quit", None)),
                      leagues=self._leagues)

    def _apply_settings(self, new: dict) -> None:
        c = self.config
        league_changed = new["league"] != c.league
        keys_changed = (
            new["toggle_key"] != c.toggle_key or new["currency_key"] != c.currency_key
            or new["icon_key"] != c.icon_key or new["settings_key"] != c.settings_key
        )
        c.league = new["league"]
        c.currency = new["currency"]
        c.toggle_key = new["toggle_key"]
        c.currency_key = new["currency_key"]
        c.icon_key = new["icon_key"]
        c.settings_key = new["settings_key"]
        c.window_alpha = new["window_alpha"]
        c.text_scale = new["text_scale"]
        c.auto_hide = new["auto_hide"]
        c.refresh_minutes = new["refresh_minutes"]
        c.clipboard_mode = new["clipboard_mode"]
        c.trade_enabled = new["trade_enabled"]
        self._save_config()

        self.repo.set_refresh_interval(c.refresh_minutes * 60)
        self.overlay.set_alpha(c.window_alpha)
        self.overlay.set_text_scale(c.text_scale)
        if keys_changed:
            self._start_hotkeys()  # ลงทะเบียนปุ่มใหม่
        if league_changed:
            self.repo.league = c.league
            self._hide_all()  # ราคาที่โชว์อยู่เป็นของลีกเก่า
            self._refresh_now()
        elif self._popup is not None:
            self._render_popup()
        elif self._icon_rows is not None:
            self._render_icons()
        elif self._showing and self._last_rows is not None:
            self._render_rows()  # อัปเดตหน่วยเงินที่อาจเปลี่ยน
        else:
            self._status(f"บันทึกการตั้งค่าแล้ว ({c.currency})")

    def _refresh_now(self) -> None:
        """ดึงราคาใหม่จาก poe.ninja ทันที (ไม่ต้องรอรอบถัดไป). เรียกจากปุ่มใน Settings."""
        self._status(f"กำลังดึงราคาลีก {self.config.league} ใหม่…")
        threading.Thread(target=self._refetch, daemon=True).start()

    def _refetch(self) -> None:
        # เช็คลีกทุกครั้งที่กด refresh: เติมดรอปดาวน์ถ้าตอนเปิดพลาด + จับลีกที่จบระหว่างเปิดค้างไว้
        switched_from = self._sync_leagues()
        try:
            league = self.repo.league
            snap = self.repo.refresh()
            if league != self.repo.league:
                return  # ผู้ใช้เปลี่ยนลีกอีกรอบระหว่างดึง — รอบใหม่จะรายงานเอง
            text = self._refetch_text(snap)
            if switched_from:
                text = f"ลีก {switched_from} จบแล้ว → เปลี่ยนเป็น {self.repo.league} ให้อัตโนมัติ · {text}"
            self.queue.put(("refreshed", (text, not snap.failed and snap.item_count > 0)))
        except Exception as exc:
            self.queue.put(("refreshed", (f"ดึงราคาไม่ได้: {exc}", False)))

    def _refetch_text(self, snap) -> str:
        """ผลการกดดึงราคาใหม่ ตามจริง: ได้ครบ / ได้บางหมวด / ไม่ได้เลย."""
        if snap.item_count == 0:
            self._no_prices = True
            return self._ready_text(None)
        if snap.failed and len(snap.failed) == len(self.repo.types):
            at = time.strftime("%H:%M", time.localtime(snap.fetched_at))
            return f"⚠ ดึงราคาใหม่ไม่ได้ (เช็คเน็ต) — ใช้ราคาเดิมเมื่อ {at} ไปก่อน จะลองใหม่ให้เอง"
        partial = f" · พลาด {len(snap.failed)} หมวด จะลองใหม่ให้เอง" if snap.failed else ""
        return (f"ดึงราคาใหม่แล้ว ({snap.item_count} รายการ, ลีก {self.repo.league}){partial} — "
                f"{self.config.toggle_key} แสดงราคา")

    # ---- โหมด Ctrl+C (รันบน Tk thread) -------------------------------------

    def _poll_clipboard(self) -> None:
        """เช็คเลขลำดับ clipboard ทุก 150ms (ถูกมาก ไม่ต้องเปิด clipboard). เปลี่ยน = ผู้เล่นก๊อปอะไรมา."""
        try:
            if self.config.clipboard_mode:
                from .capture import game_in_foreground
                from .clipboard import clipboard_sequence

                seq = clipboard_sequence()
                if self._clip_seq is None:
                    self._clip_seq = seq      # ของที่ค้างใน clipboard ก่อนเปิดโหมด ไม่ต้องตีราคา
                elif seq != self._clip_seq:
                    self._clip_seq = seq
                    if game_in_foreground():  # ของที่ก๊อปจากโปรแกรมอื่น ไม่เปิดดูเลย
                        self._on_clipboard()
            else:
                self._clip_seq = None
        except Exception as exc:  # พังแล้วต้องไม่หยุดวน
            print(f"[clipboard] {exc!r}")
        if self._running:
            self.overlay.root.after(150, self._poll_clipboard)

    def _on_clipboard(self) -> None:
        import tkinter as tk

        from .clip_price import ClipQuote, quote_item
        from .clipboard import cursor_pos
        from .item_text import parse_item_text

        try:
            text = self.overlay.root.clipboard_get()
        except tk.TclError:
            return  # clipboard ไม่ใช่ข้อความ (รูป/ไฟล์)
        item = parse_item_text(text)
        if item is None:
            return  # ไม่ใช่ไอเทมจากเกม -> ทิ้งทันที ไม่เก็บ ไม่ log
        snap = self.repo.snapshot
        if snap.item_count == 0:
            quote = ClipQuote(item.name, None, note="ยังดึงราคาไม่เสร็จ")
        else:
            quote = quote_item(snap, item)
        self._popup_token += 1
        self._follow_game()
        self._popup = {"quote": quote, "trade": None, "pos": self.overlay.local(*cursor_pos()), "snap": snap}
        if quote.trade and self.config.trade_enabled and snap.item_count:
            from .trade import TradeClient

            if self._trade is None:
                self._trade = TradeClient()
            self._popup["trade"] = "กำลังถามราคาเทรด…"
            threading.Thread(target=self._trade_worker,
                             args=(self._popup_token, item, snap), daemon=True).start()
        self._render_popup()

    def _render_popup(self) -> None:
        from .clip_price import divine_to, fmt_price
        from .trade import TradePrice

        popup = self._popup
        q = popup["quote"]
        unit = self.config.currency
        line = self.overlay.px(30)
        # เผื่อที่ให้สองบรรทัดเสมอ — ชี้ของที่ขอบล่างจอแล้วบรรทัดเทรดต้องไม่ถูกดันมาทับบรรทัดแรก
        x, y = popup["pos"][0] + 24, min(popup["pos"][1], self.overlay.monitor.height - 2 * line)
        total = q.total(unit)
        if total is not None:
            items = [OverlayItem(x, y, fmt_price(total), unit=unit, label=f"{q.title} · ninja")]
        else:
            items = [OverlayItem(x, y, q.note or "?", color="#9aa0a6", label=q.title)]
        trade = popup["trade"]
        if isinstance(trade, TradePrice):
            value = divine_to(unit, trade.divine_value, popup["snap"])
            items.append(OverlayItem(x, y + line, fmt_price(value), unit=unit,
                                     label=f"เทรด · กลาง {trade.count} ชิ้นถูกสุด (ขาย {trade.total})"))
        elif trade:
            items.append(OverlayItem(x, y + line, str(trade), color="#9aa0a6", label="เทรด ·"))
        self.overlay.render(items)
        self._showing = True
        self._last_rows = None
        self._icon_rows = None
        self._status(f"Ctrl+C: {q.title} — {self.config.toggle_key} ซ่อน")
        # ป้ายไม่ควรค้างบังจอตอนเล่น — ซ่อนเองเสมอ ไม่ขึ้นกับ auto_hide ของ F9/F7
        self._hide_after(_POPUP_SECONDS)

    def _trade_worker(self, token: int, item, snap) -> None:
        """ถามราคาเทรด GGG บน background thread — ห้ามให้ exception หลุด (ป้ายจะค้าง "กำลังถาม…")."""
        from .trade import TradeError

        try:
            price = self._trade.price_unique(self.repo.league, item.name, item.base_type,
                                             item.corrupted, snap)
            result = price if price is not None else "ไม่มีคนขายแบบซื้อได้ทันที"
        except TradeError as exc:
            result = str(exc)
        except Exception as exc:
            result = f"ถามราคาเทรดพลาด: {exc!r}"
        self.queue.put(("trade", (token, result)))

    # ---- worker (รันบน background thread) ----------------------------------

    def _scan_once(self, monitor) -> None:
        """สแกนทั้งจอ "ครั้งเดียว" แล้วส่งผลกลับ Tk thread. ไม่วนลูป ไม่ล้างจอซ้ำ = ไม่กะพริบ."""
        if self._engine is None:
            try:
                from .ocr import create_default_engine

                self._engine = create_default_engine()
            except Exception as exc:
                self._busy = False
                self.queue.put(("status", f"OCR ใช้ไม่ได้: {exc}"))
                return
        try:
            from .capture import capture_screen
            from .scan import scan_lines

            rows = scan_lines(self.repo, self._engine.recognize(capture_screen(monitor)))
            self._dump_debug(rows)
            self.queue.put(("show", rows))
        except Exception as exc:
            self._busy = False
            self.queue.put(("status", f"สแกนพลาด: {exc}"))

    def _icon_scan_once(self, monitor) -> None:
        """จำรูปทั้งจอครั้งเดียว. ครั้งแรกสุดต้องโหลดรูปไอคอนก่อน (~12 MB, เก็บไว้ในเครื่อง)."""
        try:
            import os

            from .capture import capture_screen, foreground_window_rect
            from .config import data_dir
            from .icon_scan import icon_index, scan_icons
            from .icons import IconStore

            index = icon_index(self.repo.snapshot)
            if not index:
                raise RuntimeError("ยังไม่มีราคา — รอดึงราคาให้เสร็จก่อน")
            store = self._icon_store
            if store is None:
                store = self._icon_store = IconStore(os.path.join(data_dir(), "icons"))
            library = store.load(index, lambda done, total: self.queue.put(
                ("status", f"กำลังโหลดรูปไอคอน {done}/{total} (โหลดครั้งแรกครั้งเดียว)…")))
            if len(library) == 0:
                raise RuntimeError("โหลดรูปไอคอนไม่ได้ — เช็คเน็ต แล้วกดใหม่")
            window = foreground_window_rect()
            if window is not None:  # พิกัดเดสก์ท็อป -> พิกัดในภาพของจอนี้
                window = (window[0] - monitor.left, window[1] - monitor.top, *window[2:])
            grids, rows = scan_icons(capture_screen(monitor), library, index, window)
            self._dump_icons(grids, rows)
            self.queue.put(("show_icons", (grids, rows)))
        except Exception as exc:
            print(f"[icons] {exc!r}")
            self._busy = False
            self.queue.put(("status", f"จำรูปไม่ได้: {exc}"))

    def _dump_icons(self, grids: int, rows) -> None:
        """เขียนผลจำรูปล่าสุดลง last_icons.txt (เขียนทับ) — ไว้ดูว่าช่องไหนจำเป็นอะไร."""
        try:
            import os

            from .config import data_dir

            lines = [f"({r.x:.0f},{r.y:.0f})  {r.score:.3f}  {' / '.join(r.names)}" for r in rows]
            with open(os.path.join(data_dir(), "last_icons.txt"), "w", encoding="utf-8") as f:
                f.write(f"เจอ {grids} ตาราง จำได้ {len(rows)} ชิ้น:\n\n" + "\n".join(lines) + "\n")
        except OSError:
            pass

    def _dump_debug(self, rows) -> None:
        """เขียนผลสแกนล่าสุดลง last_scan.txt (เขียนทับทุกครั้ง) — ไว้ดูว่า OCR อ่านอะไร
        และ match อะไร เวลาราคาบางตัวไม่ขึ้น. อยู่ที่ %LOCALAPPDATA%\\PoePriceHelper\\last_scan.txt"""
        try:
            import os

            from .config import data_dir

            lines = []
            for r in rows:
                if r.matched:
                    e = r.result.entry
                    val = "no-market" if not e.has_market_data else f"{e.exalted_value:g}ex"
                    tag = f"-> {r.result.key} [{r.result.method}] {val}"
                elif r.result.is_gem:
                    tag = "-> gem unknown (?)"
                else:
                    tag = "-> MISS"
                lines.append(f"{r.line.text!r}  {tag}")
            with open(os.path.join(data_dir(), "last_scan.txt"), "w", encoding="utf-8") as f:
                f.write(f"OCR อ่านได้ {len(rows)} บรรทัด:\n\n" + "\n".join(lines) + "\n")
        except Exception:
            pass

    # ---- rendering (Tk thread) ---------------------------------------------

    def _show_icons(self, grids: int, rows) -> None:
        if not rows:
            self._status("ไม่เจอตารางช่องของ — เปิดหน้าต่าง Ritual / กระเป๋า / stash แล้วกดใหม่" if not grids
                         else "จำของในช่องไม่ได้เลย — เลื่อนเมาส์ออกจากไอเทมแล้วกดใหม่ หรือใช้ Ctrl+C")
            return
        self._popup = None  # อาจกด Ctrl+C ระหว่างรอผลสแกน
        self._icon_rows = rows
        self._last_rows = None
        self._showing = True
        self._render_icons()

    def _render_icons(self) -> None:
        """ราคาต่อชิ้น มุมล่างซ้ายของแต่ละช่อง. ลงท้าย + = รูปนี้เป็นได้หลายอย่าง ราคาอย่างน้อยเท่านี้."""
        from .icon_scan import fmt_compact

        items = []
        unsure = False
        for r in self._icon_rows:
            price = r.price(self.config.currency)
            x, y = r.x + 4, r.y + r.h
            if price is None:
                items.append(OverlayItem(x, y, "?", color="#9aa0a6", slot=r.w))
                continue
            value, sure = price
            unsure = unsure or not sure
            items.append(OverlayItem(x, y, fmt_compact(value) + ("" if sure else "+"), slot=r.w,
                                     unit=self.config.currency,
                                     color="#ffd56b" if sure else "#ffb074"))
        c = self.config
        # บอกหน่วย + ปุ่มสลับ ติดกับตารางเลย — ข้อความมุมซ้ายบนอยู่ไกลสายตาจนไม่มีใครเห็น
        left = min(r.x for r in self._icon_rows)
        top = min(r.y for r in self._icon_rows)
        items.append(OverlayItem(left + 2, top - self.overlay.px(16), f"{c.currency} ต่อ 1 ชิ้น · {c.currency_key} เปลี่ยนหน่วย",
                                 unit=c.currency, color="#ececec"))
        self.overlay.render(items)
        hint = " · + = อาจแพงกว่านี้ กด Ctrl+C ดูตัวจริง" if unsure else ""
        self._status(f"จำได้ {len(self._icon_rows)} ชิ้น (ราคาต่อชิ้น, {c.currency}){hint} — {c.icon_key} ซ่อน{self._hide_hint()} · "
                     f"{c.currency_key} หน่วยเงิน")
        self._hide_after(c.auto_hide)

    def _render_rows(self) -> None:
        items = self._rows_to_items(self._last_rows, None, self.config.currency)
        self.overlay.render(items)
        rumours = self._find_rumours(self._last_rows)
        if rumours:
            top = min(line.bbox[1] for _, line in rumours)
            right = max(line.bbox[0] + line.bbox[2] for _, line in rumours)
            self.overlay.draw_rumour_panel([r for r, _ in rumours], right + 40, top)
        priced = sum(1 for r in self._last_rows if r.matched and r.result.entry.has_market_data)
        extra = f" · ข่าวลือ {len(rumours)}" if rumours else ""
        self._status(f"เจอ {priced} ราคา ({self.config.currency}){extra} — {self.config.toggle_key} ซ่อน{self._hide_hint()} · "
                     f"{self.config.currency_key} หน่วยเงิน")
        self._hide_after(self.config.auto_hide)

    def _find_rumours(self, rows):
        """หาข่าวลือ Expedition จากบรรทัด OCR. คืน list ของ (Rumour, OcrLine) ไม่ซ้ำชื่อ.
        จับเฉพาะช่วง "Island Rumours".."Requires" (กัน false positive จากหัวหน้าต่าง/
        หน้าเช็คราคา). เรียงตามตำแหน่งบนลงล่างก่อน เพื่อหาขอบเขตให้ถูก."""
        from .expedition import find_in_lines

        ordered = sorted(rows, key=lambda r: r.line.center_y)
        matches = find_in_lines([r.line.text for r in ordered])
        return [(rumour, ordered[i].line) for i, rumour in matches]

    def _rows_to_items(self, rows, region, unit) -> list[OverlayItem]:
        """แปลงผลสแกนเป็นป้ายราคา — วาด "ข้างขวาของแต่ละชิ้น" (ใช้ได้ทั้ง list และ grid).
        พิกัด OCR อิงมุมซ้ายบนของภาพที่จับ จึงบวก offset ของ region (ถ้าล็อกพื้นที่ไว้)
        ให้กลายเป็นพิกัดจอจริง."""
        from .clip_price import fmt_price
        from .specials import match_special

        off_x, off_y = (region[0], region[1]) if region is not None else (0, 0)
        items: list[OverlayItem] = []
        for r in rows:
            bx, by, bw, bh = r.line.bbox
            x = off_x + bx + bw + 8       # ชิดขวาของชื่อชิ้นนั้น
            y = off_y + by + bh / 2
            # ของพิเศษ/มุกปั่น ๆ (เช่น Random Currency -> กระจก, Unique -> Mageblood)
            # เช็คก่อนราคาปกติ เพราะชื่อพวกนี้ไม่มีใน poe.ninja อยู่แล้ว
            special = match_special(r.line.text)
            if special is not None:
                items.append(OverlayItem(x, y, special.text, unit=special.icon,
                                         color=special.color))
                continue
            if r.matched:
                e = r.result.entry
                if not e.has_market_data:
                    items.append(OverlayItem(x, y, "?", color="#9aa0a6"))
                    continue
                value = r.total(unit)
                qty = f"{r.quantity}x " if r.quantity > 1 else ""
                # text = ตัวเลขล้วน, unit = ไว้ให้ overlay เลือกไอคอน (ไม่โชว์เป็นตัวอักษร)
                items.append(OverlayItem(x, y, f"{qty}{fmt_price(value)}", unit=unit))
            elif r.result.is_gem:
                items.append(OverlayItem(x, y, "?", color="#9aa0a6"))
        return items

    # ---- ui helper ---------------------------------------------------------

    def _status(self, text: str) -> None:
        """สถานะมุมซ้ายบน หายเองเมื่อครบเวลา — ยกเว้นงานที่ยังไม่เสร็จ ("กำลัง…") ค้างจนมีผล."""
        self.overlay.show_status(f"PoE Price Check · {text}")
        if self._status_timer is not None:
            self.overlay.root.after_cancel(self._status_timer)
            self._status_timer = None
        if not text.startswith("กำลัง"):
            seconds = _NOTICE_SECONDS if text.startswith(_NOTICES) else _STATUS_SECONDS
            self._status_timer = self.overlay.root.after(seconds * 1000, self._fade_status)

    def _fade_status(self) -> None:
        self._status_timer = None
        self.overlay.clear_status()


_MUTEX_NAME = "PoePriceCheck_SingleInstance_Mutex_v1"
_ERROR_ALREADY_EXISTS = 183
_SETTINGS_EVENT_NAME = "PoePriceCheck_OpenSettings_Event_v1"


def _acquire_single_instance():
    """จองชื่อ mutex ของ Windows. คืน handle ถ้าเป็นอินสแตนซ์แรก; คืน None ถ้ามี
    โปรแกรมเปิดอยู่แล้ว. ป้องกันเปิดซ้อน — ซึ่งทำให้ตัวที่ 2+ จองปุ่มลัด (รวม Ctrl+Alt+Q)
    ไม่ได้เลย แล้วกลายเป็นปิดไม่ได้ ต้องไปฆ่าใน Task Manager."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not handle:
        return True  # จอง mutex ไม่ได้ด้วยเหตุผลแปลก ๆ -> อย่าบล็อก ปล่อยให้รันต่อ
    if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
        return None
    return handle


def _yield_to_game() -> None:
    """ลดลำดับความสำคัญของโปรแกรมลงหนึ่งขั้น — แย่ง CPU กันเมื่อไหร่ ให้เกมได้ก่อน."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetPriorityClass(ctypes.c_void_p(kernel32.GetCurrentProcess()), 0x4000)  # BELOW_NORMAL


def _is_running() -> bool:
    """มีตัวที่เปิดอยู่แล้วไหม (แค่ดู ไม่จอง)."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel32.OpenMutexW(0x00100000, False, _MUTEX_NAME)  # SYNCHRONIZE
    if handle:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
    return bool(handle)


def _is_settings_exe(path: str) -> bool:
    """ในชุดแจกมี .exe สองไฟล์ที่เป็นโปรแกรมเดียวกัน ต่างแค่ชื่อ: ไฟล์ที่ชื่อขึ้นต้นด้วย
    "Settings" = เปิดหน้าตั้งค่า (ถ้าโปรแกรมยังไม่เปิดก็เปิดให้ด้วย) — คลิกไฟล์ไหนก่อนก็ไม่ผิด."""
    import os

    return os.path.basename(path).lower().startswith("settings")


def _create_settings_event():
    """ตัวที่เปิดอยู่สร้างสัญญาณ (named event) ไว้ให้ตัวที่เปิดซ้ำสะกิด. None = สร้างไม่ได้."""
    import ctypes

    create = ctypes.windll.kernel32.CreateEventW
    create.restype = ctypes.c_void_p
    return create(None, False, False, _SETTINGS_EVENT_NAME)  # auto-reset: อ่านแล้วดับเอง


def _settings_requested(event) -> bool:
    if not event:
        return False
    import ctypes

    return ctypes.windll.kernel32.WaitForSingleObject(ctypes.c_void_p(event), 0) == 0


def _ask_running_app_for_settings() -> bool:
    """บอกตัวที่เปิดอยู่ให้เปิดหน้าตั้งค่า — ทางเข้าที่ไม่ต้องพึ่งปุ่มลัดเลย.
    คืน False ถ้าตัวที่เปิดอยู่เป็นเวอร์ชันเก่าที่ไม่มีสัญญาณนี้."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenEventW.restype = ctypes.c_void_p
    event = kernel32.OpenEventW(0x0002, False, _SETTINGS_EVENT_NAME)  # EVENT_MODIFY_STATE
    if not event:
        return False
    # ผู้ใช้เพิ่งคลิกเรา เราจึงมีสิทธิ์โฟกัส -> ยกสิทธิ์ให้ตัวเดิมดึงหน้าตั้งค่าขึ้นมาได้
    ctypes.windll.user32.AllowSetForegroundWindow(-1)
    ok = bool(kernel32.SetEvent(ctypes.c_void_p(event)))
    kernel32.CloseHandle(ctypes.c_void_p(event))
    return ok


def _warn_already_running() -> None:
    import ctypes

    ctypes.windll.user32.MessageBoxW(
        None,
        "PoE Price Check กำลังเปิดอยู่แล้ว\n\n"
        "ปิดตัวเดิมก่อน แล้วค่อยเปิดใหม่ — กด Ctrl+Alt+Q "
        "หรือกด F8 เพื่อเข้าตั้งค่าแล้วปิดโปรแกรม",
        "PoE Price Check",
        0x40,  # MB_ICONINFORMATION
    )


def _warn_startup_failed(log_path: str | None) -> None:
    import ctypes

    where = (f"รายละเอียดอยู่ในไฟล์:\n{log_path}\n\nส่งไฟล์นี้ให้ผู้พัฒนาได้เลย"
             if log_path else "รายละเอียดอยู่ในหน้าต่าง console")
    ctypes.windll.user32.MessageBoxW(
        None,
        f"PoE Price Check เปิดไม่สำเร็จ\n\n{where}",
        "PoE Price Check",
        0x10,  # MB_ICONERROR
    )


def main() -> int:
    import argparse
    import os
    import sys

    # โหมด --windowed (ไม่มี console) ทำให้ sys.stdout/stderr เป็น None -> print() จะพัง
    # จึง redirect ไปไฟล์ log แทน (อยู่ที่ %LOCALAPPDATA%\PoePriceHelper\log.txt) เผื่อ debug.
    # buffering=1 (เขียนทีละบรรทัด): ไม่งั้นถ้าโปรแกรมพัง/ถูกฆ่า log จะว่างเปล่า ไม่เหลือเบาะแส
    log_path = None
    if sys.stdout is None or sys.stderr is None:
        try:
            from .config import data_dir
            log_path = os.path.join(data_dir(), "log.txt")
            # มีตัวเดิมเปิดอยู่ = เราแค่มาสะกิดให้เปิดหน้าตั้งค่า -> อย่าล้าง log ของตัวเดิม
            logf = open(log_path, "a" if _is_running() else "w", encoding="utf-8", buffering=1)
        except Exception:
            log_path = None
            logf = open(os.devnull, "w")
        if sys.stdout is None:
            sys.stdout = logf
        if sys.stderr is None:
            sys.stderr = logf

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(prog="poe_price.app", description="PoE2 price overlay")
    parser.add_argument("--league", help="ระบุชื่อลีก (ทับค่าใน config)")
    parser.add_argument("--selftest", action="store_true",
                        help="ทดสอบ capture+OCR ครั้งเดียวแล้วออก (เช็คว่า winrt ใช้ได้ โดยเฉพาะในไฟล์ .exe)")
    parser.add_argument("--settings", action="store_true", help="เปิดพร้อมหน้าตั้งค่า")
    args = parser.parse_args()

    if args.selftest:
        from .capture import capture_screen, set_dpi_aware
        from .ocr import create_default_engine
        set_dpi_aware()
        try:
            res = create_default_engine().recognize(capture_screen())
            print(f"SELFTEST OK: OCR อ่านได้ {len(res.lines)} บรรทัด")
            return 0
        except Exception as exc:
            print(f"SELFTEST FAIL: {exc}")
            return 1

    # กันเปิดซ้อน: ถ้ามีตัวเปิดอยู่แล้ว เด้งเตือนสั้น ๆ แล้วออก (อย่าเปิดตัวที่ 2
    # ที่จองปุ่มลัดไม่ได้ -> ปิดไม่ได้ -> ค้างใน Task Manager). ถือ handle ไว้ทั้งโปรเซส
    _mutex = _acquire_single_instance()
    if _mutex is None:
        print("มีโปรแกรมเปิดอยู่แล้ว — ไม่เปิดซ้อน")
        if not _ask_running_app_for_settings():
            _warn_already_running()
        return 0

    _yield_to_game()
    exit_code = 0
    try:
        config = AppConfig.load()
        if args.league:
            config.league = args.league

        print(f"league={config.league}  (สแกนทั้งจอ)")
        print(f"เปิด overlay — {config.toggle_key} แสดง/ซ่อน · {config.currency_key} หน่วยเงิน · "
              f"{config.settings_key} ตั้งค่า · Ctrl+Alt+Q ออก")
        app = App(config)
        app._settings_event = _create_settings_event()
        app.run(open_settings=args.settings or _is_settings_exe(sys.executable))
    except Exception:
        # .exe แบบ --windowed ไม่มีหน้าต่าง cmd ให้เห็น error — ถ้าไม่เด้งบอก ผู้ใช้จะเห็นแค่
        # "กดเปิดแล้วไม่มีอะไรขึ้น" แล้วไม่มีใครรู้ว่าพังเพราะอะไร
        import traceback
        traceback.print_exc()
        _warn_startup_failed(log_path)
        exit_code = 1

    # การันตีปิดสนิท: หลัง mainloop จบ บังคับจบโปรเซสทันที กัน native thread (message
    # loop ของปุ่มลัด ฯลฯ) ค้างจน .exe ไม่ยอมหายไปจาก Task Manager
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    os._exit(exit_code)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
