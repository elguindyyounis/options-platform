"""Keep the Mac awake around market hours, so the loop (lanes, exits, scans) keeps running while the owner sleeps.

Owner decision 2026-11-30. macOS only. While the loop runs, from 90 minutes before the open until the close on trading
days, it renews a short ``caffeinate -i -s`` hold every minute. Each hold ends by itself after a few minutes, so a
crashed or stopped server never keeps the Mac awake. It places no orders and changes no setting.

It also holds while a data download still has days left (``busy``, e.g. the SPY/QQQ minute backfill, which runs only
while the market is closed: nights and weekends would otherwise stall on idle sleep), and lets go once it is done.

Limits: a closed laptop lid (with no external display) still sleeps, and ``-s`` (no system sleep) only applies on
power; ``-i`` (no idle sleep) works on battery too. Off with ``OPTPLAT_KEEP_AWAKE=0``.
"""
from __future__ import annotations

import subprocess
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from .market_clock import is_open

PRE_OPEN = timedelta(minutes=90)
TICK_S = 60.0
HOLD_S = 180  # longer than a tick, so holds overlap; ends by itself if the server dies
CAFFEINATE = ["/usr/bin/caffeinate", "-i", "-s", "-t", str(HOLD_S)]


def wanted(now: datetime) -> bool:
    """Market open now, or opening within PRE_OPEN (the clock fails closed for unknown years and holidays)."""
    return is_open(now) or is_open(now + PRE_OPEN)


class KeepAwake:
    def __init__(self, loop_running: Callable[[], bool], *,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 spawn: Callable[..., Any] = subprocess.Popen,
                 busy: Callable[[], bool] = lambda: False) -> None:
        self._loop_running, self._clock, self._spawn, self._busy = loop_running, clock, spawn, busy
        self._proc: Any = None
        self._stop = threading.Event()
        self.active = False
        self.last_error: Optional[str] = None

    def tick(self) -> None:
        if self._proc is not None:
            self._proc.poll()  # reap a finished hold; a running one keeps going and is reaped later
        if not (self._loop_running() and (wanted(self._clock()) or self._downloading())):
            self.active = False
            return
        try:
            self._proc = self._spawn(CAFFEINATE, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.active, self.last_error = False, type(exc).__name__
            return
        self.active, self.last_error = True, None

    def _downloading(self) -> bool:
        try:
            return bool(self._busy())
        except Exception:  # noqa: BLE001 - a broken check never keeps the Mac awake
            return False

    def start(self) -> None:
        def run() -> None:
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception as exc:  # noqa: BLE001 - never let this thread die quietly
                    self.active, self.last_error = False, type(exc).__name__
                self._stop.wait(TICK_S)
        threading.Thread(target=run, name="optplat-keepawake", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict[str, Any]:
        return {"active": self.active, "last_error": self.last_error}
