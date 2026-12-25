"""PriceRepository — เก็บราคาในหน่วยความจำ + cache + auto-refresh.

หน้าที่:
  - ดึงทุก exchange type พร้อมกัน (concurrent) แล้ว merge เป็น snapshot เดียว
  - เผยแพร่ snapshot แบบ atomic (อ่านระหว่าง refresh ไม่เห็นข้อมูลครึ่ง ๆ กลาง ๆ)
  - auto-refresh ตามรอบที่ตั้งได้ (ดีฟอลต์ 30 นาที) ด้วย background thread
  - หมวดไหนดึงพลาด ใช้ราคาเดิมของหมวดนั้นไปก่อน แล้วลองใหม่เฉพาะหมวดที่พลาดเร็ว ๆ นี้
  - ราคาของคนละลีกไม่ปนกัน: เปลี่ยนลีก = ทิ้งราคาเดิมทันที, ผลของลีกเก่าที่มาช้าถูกทิ้ง
  - ค้นราคาด้วยชื่อไอเทม (normalize ให้อัตโนมัติ)

ใช้ standard library ล้วน: threading + concurrent.futures.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from .client import ALL_TYPES, VARIANT_SEP, fetch_type
from .leagues import DEFAULT_LEAGUE
from .matcher import MatchResult, resolve
from .models import PriceEntry, PriceSnapshot

DEFAULT_REFRESH_SECONDS = 30 * 60
MAX_CONNECTIONS = 6  # ดึงพร้อมกันกี่หมวด — น้อยพอไม่ให้เกมสะดุดตอนรีเฟรช
RETRY_SECONDS = 60  # มีหมวดที่ดึงพลาด -> ลองใหม่ใน 1, 2, 4, … นาที (ไม่เกินรอบปกติ)
_EMPTY = PriceSnapshot(prices={}, keys_by_length={}, fetched_at=None)


class PriceRepository:
    def __init__(
        self,
        league: str = DEFAULT_LEAGUE,
        timeout: float = 30.0,
        types: tuple[str, ...] | None = None,
    ) -> None:
        self._league = league
        self.timeout = timeout
        self.types = types if types is not None else ALL_TYPES
        self._lock = threading.Lock()
        self._snapshot = _EMPTY
        self._generation = 0
        self._parts: dict[str, dict[str, PriceEntry]] = {}  # ราคาล่าสุดแยกตามหมวด (ของลีกปัจจุบัน)
        self._started = 0          # ลำดับของรอบดึงที่เริ่มล่าสุด
        self._applied: dict[str, int] = {}  # หมวด -> ลำดับของรอบดึงที่ใช้ผลล่าสุด
        self._failed: set[str] = set()      # หมวดที่ครั้งล่าสุดดึงพลาด
        self._interval: float = DEFAULT_REFRESH_SECONDS
        self._full_at = 0.0        # เวลา (monotonic) ที่เริ่มดึงครบทุกหมวดครั้งล่าสุด
        self._retries = 0          # จำนวนรอบติดกันที่ยังมีหมวดพลาด
        self._stopped = False
        self._timer: threading.Timer | None = None
        self._on_update: list = []

    # ---- ลีก ---------------------------------------------------------------

    @property
    def league(self) -> str:
        with self._lock:
            return self._league

    @league.setter
    def league(self, value: str) -> None:
        """เปลี่ยนลีก = ล้างราคาเดิมทันที — ไม่มีราคา ดีกว่าโชว์ราคาผิดลีก."""
        with self._lock:
            self._set_league(value)

    def switch_league(self, old: str, new: str) -> bool:
        """ย้ายจาก old ไป new เฉพาะเมื่อยังใช้ old อยู่. คืน False = มีคนเปลี่ยนไปแล้ว ไม่ทับให้."""
        with self._lock:
            if self._league != old:
                return False
            self._set_league(new)
            return True

    def _set_league(self, league: str) -> None:
        """(เรียกตอนถือ lock อยู่)"""
        if league == self._league:
            return
        self._league = league
        self._parts = {}
        self._failed = set()
        self._snapshot = _EMPTY
        self._retries = 0

    # ---- อ่านสถานะ (thread-safe) -------------------------------------------

    @property
    def snapshot(self) -> PriceSnapshot:
        with self._lock:
            return self._snapshot

    @property
    def generation(self) -> int:
        """เพิ่มขึ้น 1 ทุกครั้งที่ refresh สำเร็จ — ใช้เช็คว่าราคาเปลี่ยนไหม
        (มีประโยชน์ตอนทำ OCR cache ในอนาคต)."""
        with self._lock:
            return self._generation

    @property
    def item_count(self) -> int:
        return self.snapshot.item_count

    @property
    def last_fetched_at(self) -> float | None:
        return self.snapshot.fetched_at

    def on_update(self, callback) -> None:
        """ลงทะเบียน callback ที่จะถูกเรียกหลัง refresh สำเร็จทุกครั้ง.
        callback ถูกเรียกบน background thread — ฝั่ง UI ต้อง marshal เอง."""
        self._on_update.append(callback)

    # ---- ดึงราคา -----------------------------------------------------------

    def fetch(self, only: tuple[str, ...] | None = None) -> PriceSnapshot:
        """ดึงทุก type แบบขนาน (หรือเฉพาะ only), merge, แล้ว publish snapshot ใหม่.

        type ไหนพลาดจะใช้ราคาเดิมของ type นั้น (ลีกเดียวกัน) และมีชื่ออยู่ใน snapshot.failed.
        ลีกเปลี่ยนระหว่างดึง = ทิ้งผล แล้วดึงของลีกใหม่ให้ครบแทน. คืน snapshot ปัจจุบัน."""
        while (snapshot := self._fetch_once(only)) is None:
            only = None
        return snapshot

    def _fetch_once(self, only: tuple[str, ...] | None) -> PriceSnapshot | None:
        """ดึงหนึ่งรอบ. None = ลีกถูกเปลี่ยนระหว่างดึง ผลรอบนี้ใช้ไม่ได้."""
        types = only if only is not None else self.types
        with self._lock:
            league = self._league
            self._started += 1
            ticket = self._started
            if only is None:
                self._full_at = time.monotonic()
        with ThreadPoolExecutor(max_workers=max(1, min(MAX_CONNECTIONS, len(types)))) as pool:
            results = list(pool.map(lambda t: self._safe_fetch_type(league, t), types))

        with self._lock:
            if league != self._league:
                print(f"[PriceRepository] dropped late result of league {league!a}")
                return None
            fresh = False
            for t, result in zip(types, results):
                if ticket < self._applied.get(t, 0):
                    continue  # รอบที่เริ่มทีหลังได้ผลของหมวดนี้ไปก่อนแล้ว
                self._applied[t] = ticket
                if result is None:
                    self._failed.add(t)
                    continue
                self._failed.discard(t)
                fresh = True
                # ได้ผลว่าง ๆ ทั้งที่เคยมีราคา = poe.ninja น่าจะสะดุดชั่วคราว -> คงของเดิม
                if result or t not in self._parts:
                    self._parts[t] = result
            failed = tuple(t for t in self.types if t in self._failed)
            self._retries = self._retries + 1 if failed else 0
            if not fresh:
                # ไม่ได้อะไรเลย (น่าจะเน็ตหลุด) -> คงราคาเดิม + เวลาเดิมไว้ แค่จดว่าพลาด
                self._snapshot = replace(self._snapshot, failed=failed)
                return self._snapshot
            snapshot = self._merge(failed)
            self._snapshot = snapshot
            self._generation += 1

        for callback in list(self._on_update):
            try:
                callback(snapshot)
            except Exception as exc:  # callback พังไม่ควรทำให้ refresh พัง
                print(f"[PriceRepository] on_update callback failed: {exc}")
        return snapshot

    def _merge(self, failed: tuple[str, ...]) -> PriceSnapshot:
        """รวมทุกหมวดเป็น snapshot เดียว (เรียกตอนถือ lock อยู่).
        ชื่อซ้ำข้ามหมวด: หมวดที่มาก่อนใน self.types ชนะ (exchange มาก่อนยูนีค —
        ราคา exchange เป็นของชิ้นเดียวกันเป๊ะ ส่วนยูนีคเป็นราคาคร่าว ๆ ตามชื่อ)."""
        merged: dict[str, PriceEntry] = {}
        variants: dict[str, PriceEntry] = {}
        for t in self.types:
            for key, entry in self._parts.get(t, {}).items():
                (variants if VARIANT_SEP in key else merged).setdefault(key, entry)
        keys_by_length: dict[int, list[str]] = {}
        for key in merged:
            keys_by_length.setdefault(len(key), []).append(key)
        return PriceSnapshot(prices=merged, keys_by_length=keys_by_length,
                             fetched_at=time.time(), variants=variants, failed=failed)

    def _safe_fetch_type(self, league: str, exchange_type: str) -> dict[str, PriceEntry] | None:
        """None = ดึงไม่สำเร็จ (ต่างจาก {} = สำเร็จแต่ไม่มีรายการ)."""
        try:
            return fetch_type(league, exchange_type, self.timeout)
        except Exception as exc:
            print(f"[PriceRepository] {exc}")
            return None

    # ---- auto-refresh ------------------------------------------------------

    def start_auto_refresh(self, interval: float | None = None) -> None:
        """ดึงทันที 1 ครั้ง แล้วตั้งให้ดึงซ้ำทุก ๆ interval วินาทีเบื้องหลัง."""
        if interval is not None:
            self._interval = interval
        self.refresh()

    def refresh(self) -> PriceSnapshot:
        """ดึงครบทุกหมวดเดี๋ยวนี้ แล้วเริ่มนับรอบถัดไปใหม่."""
        try:
            return self.fetch()
        finally:
            self._schedule()

    def set_refresh_interval(self, seconds: float) -> None:
        """เปลี่ยนรอบรีเฟรช — มีผลทันที นับจากครั้งที่ดึงล่าสุด."""
        self._interval = seconds
        with self._lock:
            waiting = self._timer is not None
        if waiting:
            self._schedule()

    def _next_delay(self) -> float:
        """อีกกี่วินาทีถึงรอบถัดไป (เรียกตอนถือ lock อยู่)."""
        full = max(1.0, self._full_at + self._interval - time.monotonic())
        if self._snapshot.failed:
            return min(full, RETRY_SECONDS * 2 ** min(max(self._retries - 1, 0), 10))
        return full

    def _schedule(self) -> None:
        """ตั้งเวลารอบถัดไป แทนที่ของเดิมเสมอ -> มีตัวจับเวลาแค่ตัวเดียว."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if self._stopped:
                return
            self._timer = threading.Timer(self._next_delay(), self._tick)
            self._timer.daemon = True
            self._timer.start()

    def _tick(self) -> None:
        with self._lock:
            failed = self._snapshot.failed
            due = time.monotonic() - self._full_at >= self._interval - 1
        try:
            # ยังไม่ถึงรอบเต็ม = ตื่นมาลองเฉพาะหมวดที่พลาด (ไม่กวน poe.ninja เกินจำเป็น)
            self.fetch(failed if failed and not due else None)
        finally:
            self._schedule()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    # ---- ค้นราคา -----------------------------------------------------------

    def get(self, name: str) -> PriceEntry | None:
        """ค้นราคาแบบ exact ด้วยชื่อไอเทม (จะ normalize ให้เอง). คืน None ถ้าไม่เจอเป๊ะ.
        ถ้าต้องการให้ทนชื่อเพี้ยน (OCR) ใช้ match() แทน."""
        from .normalizer import normalize

        return self.snapshot.prices.get(normalize(name))

    def match(self, name: str) -> MatchResult:
        """จับคู่ชื่อไอเทมเข้ากับราคาแบบ fuzzy: gem -> exact -> prefix -> fuzzy.
        คืน MatchResult เสมอ (แม้ miss) — ดู .matched(), .entry, .method, .exact."""
        return resolve(self.snapshot, name)

    # ---- context manager ---------------------------------------------------

    def __enter__(self) -> PriceRepository:
        return self

    def __exit__(self, *exc) -> None:
        self.stop()
