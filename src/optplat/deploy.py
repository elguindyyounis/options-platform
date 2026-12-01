"""Build id and the refresh-triggered update request. Paper research app: nothing here touches orders or risk.

The Mac runs a managed checkout of the ``stable`` branch (see docs/DEPLOYMENT.md). ``build_id`` is the commit of
that checkout. ``request_update`` starts ``deploy/update.sh`` in the background, but only when the server was
installed as managed (``OPTPLAT_MANAGED=1``), only once per ``MIN_INTERVAL_S``, and it takes no input from the caller:
no branch, commit or command can be chosen through the API."""
from __future__ import annotations

import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from .market_clock import CLOSE, EARLY_CLOSE, EARLY_CLOSES, HOLIDAYS, NY

ROOT = Path(__file__).resolve().parents[2]
MIN_INTERVAL_S = 300
# No restart in the last half hour of a session or just after it (board B-20261201-3, 2026-12-02): a restart starts with
# a cold engine cycle of several minutes, and on 2026-12-01 one at 15:45 New York left the day-only lanes unchecked until
# the close, so their trades were carried overnight. The updater defers to its next run (hourly, or the next refresh).
HOLD_BEFORE_CLOSE = timedelta(minutes=30)
HOLD_AFTER_CLOSE = timedelta(minutes=10)
_last_request = 0.0


def build_id(root: Path = ROOT) -> str:
    """Short commit id of the running checkout, or "unknown" (not a git checkout, or git missing)."""
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or "unknown" if out.returncode == 0 else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def request_update(root: Path = ROOT, now: Optional[float] = None, launch: Any = None) -> dict[str, Any]:
    """Ask the managed updater to check ``stable``. Returns a status; never raises."""
    global _last_request
    if os.environ.get("OPTPLAT_MANAGED") != "1":
        return {"status": "UNMANAGED", "queued": False}
    script = root / "deploy" / "update.sh"
    if not script.is_file():
        return {"status": "UNMANAGED_NO_UPDATER", "queued": False}
    t = time.monotonic() if now is None else now
    if _last_request and t - _last_request < MIN_INTERVAL_S:
        return {"status": "RECENT_CHECK_OR_IN_PROGRESS", "queued": False}
    _last_request = t
    try:
        (launch or _launch)(script)
    except OSError:
        return {"status": "UPDATER_LAUNCH_FAILED", "queued": False}
    return {"status": "QUEUED", "queued": True}


def restart_held(now: Optional[datetime] = None) -> bool:
    """True inside the closing window of a NYSE session day (30 minutes before the close to 10 after; early closes
    count). A year without a holiday table holds nothing, so updates are never blocked for good."""
    local = (now or datetime.now(timezone.utc)).astimezone(NY)
    day = local.date()
    if day.year not in HOLIDAYS or day.weekday() >= 5 or day in HOLIDAYS[day.year]:
        return False
    close = datetime.combine(day, EARLY_CLOSE if day in EARLY_CLOSES.get(day.year, frozenset()) else CLOSE, NY)
    return close - HOLD_BEFORE_CLOSE <= local < close + HOLD_AFTER_CLOSE


def _launch(script: Path) -> None:
    subprocess.Popen(["/bin/bash", str(script)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def wait_for_cycle_end(max_wait_s: float = 600.0, poll_s: float = 10.0, get: Any = None, sleep: Any = time.sleep,
                       clock: Any = time.monotonic) -> str:
    """Wait (at most ``max_wait_s``) while the running server is in the middle of an engine cycle, so a restart does not
    cut it short. Returns "QUIET", "TIMEOUT" or "NO_ANSWER" (server not answering: nothing to protect). Never raises."""
    get = get or _status_from_local_server
    end = clock() + max_wait_s
    while True:
        try:
            status = get()
        except Exception:  # noqa: BLE001
            status = None
        if not isinstance(status, dict):
            return "NO_ANSWER"
        if not status.get("cycle_in_progress_since"):
            return "QUIET"
        if clock() >= end:
            return "TIMEOUT"
        sleep(poll_s)


def _status_from_local_server() -> Optional[dict[str, Any]]:
    import json
    from urllib.request import ProxyHandler, Request, build_opener

    from .feed_alarm import DATA, read_config
    cfg = read_config(DATA / "config.env")
    req = Request(f"http://127.0.0.1:{cfg.get('OPTPLAT_PORT', '8800')}/api/engine/status",
                  headers={"X-API-Token": cfg.get("OPTPLAT_API_TOKEN", "")})
    with build_opener(ProxyHandler({})).open(req, timeout=8) as r:
        return json.loads(r.read(5_000_000))


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["wait-cycle"]:
        print(f"engine cycle: {wait_for_cycle_end()}")
