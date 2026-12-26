"""หน้าต่างตั้งค่า (Settings) + หน้าวิธีใช้งาน (Help).

เป็นหน้าต่าง Tk ปกติ (มีกรอบ คลิกได้) แยกจาก overlay ที่คลิกทะลุ. เปิดด้วยปุ่ม F8
(เปลี่ยนได้) หรือเปิดโปรแกรมซ้ำ.
ใช้ฟอนต์ Leelawadee UI (ไทยคมชัด) + ตัวหนา ให้อ่านง่าย.
"""

from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import font as tkfont
from tkinter import ttk

from .config import AUTO_HIDE_CHOICES, REFRESH_CHOICES, TEXT_SCALE_CHOICES, AppConfig
from .hotkeys import KEY_ORDER
from .leagues import DEFAULT_LEAGUE

_CURRENCIES = ["divine", "exalted", "chaos"]
# fallback เมื่อยังดึงรายชื่อลีกจาก poe.ninja ไม่ได้ (เพิ่งเปิด/เน็ตพัง) —
# ปกติรายการจริงมาจาก client.fetch_league_index() ผ่านพารามิเตอร์ leagues ของ open_settings
_LEAGUE_SUGGESTIONS = [DEFAULT_LEAGUE, f"HC {DEFAULT_LEAGUE}", "Standard", "Hardcore"]

# ลิงก์สนับสนุน (YouTube membership) — เปิดในเบราว์เซอร์ ไม่ล็อกฟีเจอร์ใด ๆ
SUPPORT_URL = "https://www.youtube.com/c/NokrangerChannel/join"

# ฟอนต์ที่ไทยคมชัด (มีในทุก Windows; ถ้าไม่มี Tk จะ fallback ให้เอง)
_FONT = "Leelawadee UI"
_FG = "#1a1a1a"          # สีตัวอักษรเข้ม อ่านชัด


def _hide_label(seconds: int) -> str:
    return f"{seconds} วินาที" if seconds else "ไม่หายเอง (กดปุ่มซ้ำ)"


_TEXT_SCALE_LABELS = {100: "ปกติ", 125: "ใหญ่", 150: "ใหญ่มาก", 200: "ใหญ่สุด"}


def _fonts():
    return {
        "base": tkfont.Font(family=_FONT, size=12),
        "label": tkfont.Font(family=_FONT, size=12, weight="bold"),
        "btn": tkfont.Font(family=_FONT, size=13, weight="bold"),
        "head": tkfont.Font(family=_FONT, size=15, weight="bold"),
    }


def open_help(parent: tk.Misc) -> tk.Toplevel:
    """หน้าต่าง 'วิธีใช้งาน' — อธิบายการใช้งานเป็นภาษาไทยชัด ๆ."""
    win = tk.Toplevel(parent)
    win.title("วิธีใช้งาน — PoE Price Check")
    win.attributes("-topmost", True)
    win.resizable(False, False)
    f = _fonts()

    txt = tk.Text(win, width=50, height=28, wrap="word", font=f["base"],
                  bg="#ffffff", fg=_FG, padx=20, pady=16, relief="flat",
                  cursor="arrow", spacing2=2)
    txt.tag_configure("h", font=f["head"], foreground="#10508c", spacing1=12, spacing3=6)
    txt.tag_configure("b", font=f["label"])

    def add(text: str, tag: str | None = None):
        txt.insert("end", text + "\n", tag) if tag else txt.insert("end", text + "\n")

    add("วิธีใช้งาน 4 ขั้นตอน", "h")
    add("1. ตั้งเกมเป็นโหมด Windowed หรือ Borderless")
    add("    (ห้าม Fullscreen เด็ดขาด — ไม่งั้นจอดำ ราคาไม่ขึ้น)")
    add("2. เปิดโปรแกรม รอมุมซ้ายบนขึ้น “พร้อม! ได้ราคา…”")
    add("3. ในเกม เปิดหน้าต่างของ / ค่าเงิน / รางวัล")
    add("4. กด F9 → ราคาจะโผล่ข้างของแต่ละชิ้น (กดอีกครั้ง = ซ่อน)")

    add("ปุ่มลัด", "h")
    add("F9     แสดง / ซ่อนราคา")
    add("F7     จำรูปของในช่อง (Ritual / กระเป๋า / stash)")
    add("F6     สลับหน่วยเงิน (divine / exalted / chaos)")
    add("F8     เปิดหน้าตั้งค่า (หรือเปิดไฟล์ Settings ในโฟลเดอร์โปรแกรม)")
    add("Ctrl + Alt + Q     ปิดโปรแกรม")

    add("เคล็ดลับ", "h")
    add("•  เลื่อนหน้า/เปลี่ยนของ แล้วกด F9 ใหม่ เพื่ออ่านอีกรอบ")
    add("•  ราคาจาก F9 / F7 หายเองใน 30 วินาที — ปรับหรือปิดได้ในหน้าตั้งค่า (F8)")
    add("•  ตัวหนังสือเล็กไป? ปรับ “ขนาดตัวหนังสือราคา” ในหน้าตั้งค่า (F8)")
    add("•  มีหลายจอ: ราคาขึ้นที่จอที่เกมอยู่เอง ไม่ต้องตั้งอะไร")
    add("•  กด F8 แล้วเกมถ่ายภาพหน้าจอ = ปุ่มชนกับเกม เปลี่ยน “ปุ่มเปิดหน้านี้” เป็นปุ่มอื่นได้")
    add("•  ลีกจบเมื่อไหร่ โปรแกรมเปลี่ยนเป็นลีกใหม่ให้เอง (HC ไป HC)")
    add("•  อยากเลือกเองก็ได้ ในช่อง League")
    add("•  ราคาอัปเดตเองทุก 30 นาที (ปรับได้ในหน้าตั้งค่า) — อยากได้สดกด “ดึงราคาใหม่ตอนนี้”")
    add("•  ราคายูนีค = ราคาเฉลี่ยบน poe.ninja (ไม่ดู roll / corrupt ของชิ้นจริง)")

    add("โหมดจำรูป F7 (หน้าต่างที่ไม่มีชื่อ)", "h")
    add("•  เปิดหน้าต่าง Ritual / กระเป๋า / stash เลื่อนเมาส์ออกจากไอเทม แล้วกด F7")
    add("•  ราคาขึ้นในแต่ละช่อง เป็นราคาต่อ 1 ชิ้น (กดอีกครั้ง = ซ่อน)")
    add("•  ไอคอนหน้าตัวเลข = หน่วยเงิน กด F6 เปลี่ยนได้ทันที")
    add("•  ลงท้าย + = รูปนี้มีหลายแบบ ราคาอย่างน้อยเท่านี้ — กด Ctrl+C ดูตัวจริง")
    add("•  ช่องที่ไม่มีราคา = จำไม่ได้ / rare / magic")
    add("•  ครั้งแรกต้องโหลดรูปไอคอนก่อน (~12 MB ครั้งเดียว)")

    add("โหมด Ctrl+C (แม่นที่สุด)", "h")
    add("•  เอาเมาส์ชี้ไอเทมในเกม แล้วกด Ctrl+C — ราคาขึ้นข้างเมาส์ (หายเองใน 15 วินาที)")
    add("•  ใช้กับเกมภาษาไทยได้ (F9 อ่านได้แค่ชื่ออังกฤษ)")
    add("•  รู้ชื่อ + ฐานเป๊ะ ยูนีคได้ราคาของฐานนั้นจริง (เช่น Runemastered)")
    add("•  เปิด “ถามราคาเทรดจริง” = ยูนีคจะได้ราคาจากเว็บเทรด GGG ด้วย")
    add("   (ค่ากลางของ 10 ชิ้นที่ซื้อได้ทันทีถูกสุด · ไม่ใช้บัญชีของคุณ)")

    add("ราคาไม่ขึ้น? เช็คนี่", "h")
    add("•  เกมต้องเป็น Windowed / Borderless")
    add("•  ถ้าขึ้น “ดึงราคาไม่ได้” → กด “ดึงราคาใหม่ตอนนี้”")
    add("•  ยูนีคที่ยังไม่ identify (เห็นแค่ชื่อฐาน) ตีราคาไม่ได้")
    add("•  ของบางชนิด (เจมตัด / Precursor Tablet) ยังไม่รองรับ")

    txt.configure(state="disabled")
    txt.pack(fill="both", expand=True)

    style = ttk.Style(win)
    style.configure("Help.TButton", font=f["btn"], padding=(24, 10))
    ttk.Button(win, text="ปิด (Close)", style="Help.TButton",
               command=win.destroy).pack(pady=(0, 16))

    win.transient(parent)
    win.grab_set()
    win.focus_force()
    win.update_idletasks()
    return win


def open_settings(parent: tk.Misc, config: AppConfig, on_save, on_refresh=None, on_quit=None,
                  leagues: list[str] | None = None) -> tk.Toplevel:
    win = tk.Toplevel(parent)
    win.title("PoE Price Check — ตั้งค่า (Settings)")
    win.attributes("-topmost", True)
    win.resizable(False, False)
    f = _fonts()

    style = ttk.Style(win)
    style.configure(".", font=f["base"])
    style.configure("TButton", font=f["btn"], padding=(26, 8))
    style.configure("Lbl.TLabel", font=f["label"], foreground=_FG)      # ป้ายตัวหนา เข้ม
    style.configure("Dim.TLabel", font=f["base"], foreground="#777777")
    win.option_add("*TCombobox*Listbox.font", f["base"])
    win.option_add("*TCombobox*Listbox.selectBackground", "#3478f6")

    frm = ttk.Frame(win, padding=20)
    frm.grid()
    pad = {"padx": 10, "pady": 4}

    def row_label(r: int, text: str) -> None:
        ttk.Label(frm, text=text, style="Lbl.TLabel").grid(row=r, column=0, sticky="w", **pad)

    # ปุ่มวิธีใช้งาน (เด่นบนสุด — คนไม่อ่านหน้าเว็บจะได้เห็นในแอป)
    ttk.Button(frm, text="📖  วิธีใช้งานโปรแกรม (How to use)",
               command=lambda: open_help(win)).grid(row=0, column=0, columnspan=2,
                                                     sticky="ew", padx=10, pady=(0, 6))
    ttk.Separator(frm, orient="horizontal").grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))

    # ลีก — รายการจาก poe.ninja (ถ้าดึงได้) ไม่งั้นใช้ fallback; ยังพิมพ์ชื่อเองได้เสมอ
    row_label(2, "ลีก (League)")
    league_values = list(leagues) if leagues else list(_LEAGUE_SUGGESTIONS)
    if config.league not in league_values:
        league_values.insert(0, config.league)
    league_var = tk.StringVar(value=config.league)
    ttk.Combobox(frm, textvariable=league_var, width=24, font=f["base"],
                 values=league_values).grid(row=2, column=1, **pad)
    if on_refresh is not None:
        def refresh() -> None:
            refresh_btn.state(["disabled"])  # กันกดซ้ำระหว่างดึง
            msg.config(text="กำลังดึงราคาใหม่… (refreshing)", foreground="#777777")
            on_refresh()

        def refresh_done(text: str, ok: bool) -> None:
            """App เรียกเมื่อดึงเสร็จ (Tk thread) — ไม่งั้นข้อความ "กำลังดึง…" ค้างเหมือนยังไม่เสร็จ."""
            refresh_btn.state(["!disabled"])
            msg.config(text=("✓ " if ok else "") + text, foreground="#2d7d2d" if ok else "#c0392b")

        refresh_btn = ttk.Button(frm, text="ดึงราคาใหม่ตอนนี้ (Refresh prices)", command=refresh)
        refresh_btn.grid(row=3, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 4))
        win.refresh_done = refresh_done

    # หน่วยเงิน
    row_label(4, "หน่วยเงิน (Currency)")
    currency_var = tk.StringVar(value=config.currency)
    ttk.Combobox(frm, textvariable=currency_var, width=24, state="readonly", font=f["base"],
                 values=_CURRENCIES).grid(row=4, column=1, **pad)

    # ปุ่มลัด
    toggle_var = tk.StringVar(value=config.toggle_key)
    currkey_var = tk.StringVar(value=config.currency_key)
    setkey_var = tk.StringVar(value=config.settings_key)
    iconkey_var = tk.StringVar(value=config.icon_key)
    for r, (label, var) in enumerate([
        ("ปุ่มแสดง/ซ่อน (Show/Hide)", toggle_var),
        ("ปุ่มสลับหน่วยเงิน (Switch Currency)", currkey_var),
        ("ปุ่มจำรูปในช่อง (Icon scan)", iconkey_var),
        ("ปุ่มเปิดหน้านี้ (Settings)", setkey_var),
    ], start=5):
        row_label(r, label)
        ttk.Combobox(frm, textvariable=var, width=24, state="readonly", font=f["base"],
                     values=KEY_ORDER).grid(row=r, column=1, **pad)

    # ความทึบ
    row_label(9, "ความทึบ (Opacity)")
    alpha_var = tk.IntVar(value=config.window_alpha)
    ttk.Scale(frm, from_=60, to=255, variable=alpha_var, orient="horizontal",
              length=210).grid(row=9, column=1, **pad)

    # ขนาดตัวหนังสือของราคาบนจอ (ไม่ใช่ของหน้านี้)
    row_label(10, "ขนาดตัวหนังสือราคา (Text size)")
    scale_choices = {_TEXT_SCALE_LABELS[n]: n for n in TEXT_SCALE_CHOICES}
    scale_var = tk.StringVar(value=_TEXT_SCALE_LABELS[config.text_scale])
    ttk.Combobox(frm, textvariable=scale_var, width=24, state="readonly", font=f["base"],
                 values=list(scale_choices)).grid(row=10, column=1, **pad)

    # หายเอง (F9/F7) — ป้าย Ctrl+C หายเองใน 15 วินาทีอยู่แล้ว
    row_label(11, "ราคาหายเอง (Auto-hide)")
    hide_choices = {_hide_label(n): n for n in sorted({*AUTO_HIDE_CHOICES, config.auto_hide})}
    hide_var = tk.StringVar(value=_hide_label(config.auto_hide))
    ttk.Combobox(frm, textvariable=hide_var, width=24, state="readonly", font=f["base"],
                 values=list(hide_choices)).grid(row=11, column=1, **pad)

    # รอบรีเฟรชราคา
    row_label(12, "ดึงราคาใหม่ทุก (Refresh)")
    refresh_choices = {f"{n} นาที": n for n in REFRESH_CHOICES}
    refresh_var = tk.StringVar(value=f"{config.refresh_minutes} นาที")
    ttk.Combobox(frm, textvariable=refresh_var, width=24, state="readonly", font=f["base"],
                 values=list(refresh_choices)).grid(row=12, column=1, **pad)

    # โหมด Ctrl+C + ราคาเทรด GGG (ต่อเน็ตเพิ่มอีกที่ จึงปิดไว้เป็นค่าเริ่มต้น)
    clip_var = tk.BooleanVar(value=config.clipboard_mode)
    trade_var = tk.BooleanVar(value=config.trade_enabled)
    ttk.Checkbutton(frm, text="โหมด Ctrl+C — กด Ctrl+C บนไอเทมในเกม = ขึ้นราคาข้างเมาส์",
                    variable=clip_var).grid(row=13, column=0, columnspan=2, sticky="w", padx=10, pady=(6, 2))
    ttk.Checkbutton(frm, text="ถามราคาเทรดจริงจาก pathofexile.com ด้วย (ยูนีค, ต่อเน็ตเพิ่ม)",
                    variable=trade_var).grid(row=14, column=0, columnspan=2, sticky="w", padx=10, pady=(2, 6))

    msg = ttk.Label(frm, text="", style="Lbl.TLabel", foreground="#c0392b", wraplength=480)
    msg.grid(row=15, column=0, columnspan=2, sticky="w", padx=10)

    def save() -> None:
        keys = (toggle_var.get(), currkey_var.get(), iconkey_var.get(), setkey_var.get())
        if len(set(keys)) < len(keys):
            msg.config(text="ปุ่มลัดซ้ำกัน — เลือกไม่ให้ซ้ำ  (duplicate keys)", foreground="#c0392b")
            return
        result = {
            "league": league_var.get().strip() or config.league,
            "currency": currency_var.get(),
            "toggle_key": toggle_var.get(),
            "currency_key": currkey_var.get(),
            "icon_key": iconkey_var.get(),
            "settings_key": setkey_var.get(),
            "window_alpha": int(alpha_var.get()),
            "text_scale": scale_choices[scale_var.get()],
            "auto_hide": hide_choices[hide_var.get()],
            "refresh_minutes": refresh_choices[refresh_var.get()],
            "clipboard_mode": bool(clip_var.get()),
            "trade_enabled": bool(trade_var.get()),
        }
        win.destroy()
        on_save(result)

    btns = ttk.Frame(frm)
    btns.grid(row=16, column=0, columnspan=2, pady=(12, 0))
    ttk.Button(btns, text="บันทึก (Save)", command=save).grid(row=1, column=0, padx=10)
    ttk.Button(btns, text="ยกเลิก (Cancel)", command=win.destroy).grid(row=1, column=1, padx=10)

    if on_quit is not None:
        ttk.Separator(frm, orient="horizontal").grid(row=17, column=0, columnspan=2, sticky="ew", pady=(16, 6))

        def quit_app() -> None:
            win.destroy()
            on_quit()

        ttk.Button(frm, text="⨯  ปิดโปรแกรม (Quit)", command=quit_app).grid(row=18, column=0, columnspan=2, pady=(2, 0))
        ttk.Label(frm, text="(หรือกด Ctrl+Alt+Q ได้ทุกเมื่อ)", style="Dim.TLabel").grid(
            row=19, column=0, columnspan=2)

    ttk.Separator(frm, orient="horizontal").grid(row=20, column=0, columnspan=2, sticky="ew", pady=(14, 8))
    support = ttk.Label(frm, text="❤  สนับสนุนผู้พัฒนา — สมัครสมาชิกช่อง Nokranger (YouTube)",
                        foreground="#cc0000", cursor="hand2", style="Lbl.TLabel")
    support.grid(row=21, column=0, columnspan=2)
    support.bind("<Button-1>", lambda _e: webbrowser.open(SUPPORT_URL))

    ttk.Label(frm, text="ข้อมูลราคาจาก poe.ninja", style="Dim.TLabel").grid(
        row=22, column=0, columnspan=2, pady=(6, 0))

    # จอเตี้ย (โน้ตบุ๊ก 1080p ที่ scale 125-150%): ลดตัวหนังสือจนปุ่มบันทึกไม่ตกขอบจอ
    win.update_idletasks()
    room = win.winfo_screenheight() - round(win.winfo_fpixels("1i"))  # เผื่อแถบชื่อ + taskbar ~1 นิ้ว
    while win.winfo_reqheight() > room and f["base"].cget("size") > 7:
        for font in f.values():
            font.configure(size=font.cget("size") - 1)
        win.update_idletasks()

    # ห้าม transient(parent): parent คือ overlay ซึ่งซ่อนตัวเองเมื่อไม่มีอะไรโชว์ — หน้านี้จะหายตามไปด้วย
    win.grab_set()
    win.focus_force()
    win.update_idletasks()
    return win
