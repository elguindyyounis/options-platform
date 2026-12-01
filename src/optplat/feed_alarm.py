"""Alarm when IBKR data stops during US market hours (owner request 2026-12-01).

Run every 5 minutes by launchd (com.optionsplatform.feedalarm, set up by deploy/setup_unattended_mac.sh):

    python -m optplat.feed_alarm

Reads the local dashboard (the token from config.env, never printed). While the market is open it raises a problem when
the platform does not answer, the IBKR data connection is not connected, or no live IBKR quote arrived for
STALE_QUOTE_S. A problem must be seen on two checks in a row (about 5 minutes) before it alerts, repeats every
REMIND_S while it lasts, and sends "back to normal" once it clears. Alerts go to a Mac notification and, when
OPTPLAT_ALERT_NTFY_TOPIC is set, to the free ntfy phone app (the message holds no account ids or secrets).
Read-only: it changes nothing on the platform.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.request import ProxyHandler, Request, build_opener

STALE_QUOTE_S = 600
REMIND_S = 3600
CONFIRM_CHECKS = 2
DATA = Path(os.environ.get("OPTPLAT_DATA_DIR", str(Path.home() / "Library/Application Support/OptionsPlatform")))


def read_config(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of config.env (read, never sourced)."""
    out: dict[str, str] = {}
    try:
        for line in path.read_text().splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:]
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def problem(status: Optional[dict[str, Any]], feed: Optional[dict[str, Any]], now: datetime) -> Optional[str]:
    """What is wrong right now, in plain words, or None. ``status`` None means the platform did not answer."""
    if status is None:
        return "The platform is not answering on this Mac."
    if not (status.get("market") or {}).get("open"):
        return None
    conn = (feed or {}).get("connection") or {}
    if not conn.get("connected"):
        return f"IBKR data is not connected ({conn.get('state') or 'unknown'}). Check IB Gateway."
    last = conn.get("last_quote_at")
    try:
        age = (now - datetime.fromisoformat(last)).total_seconds() if last else None
    except (TypeError, ValueError):
        age = None
    if age is None or age > STALE_QUOTE_S:
        mins = "no" if age is None else f"{int(age // 60)} minutes without a"
        return f"IBKR is connected but there has been {mins} live quote during market hours."
    return None


def step(state: dict[str, Any], issue: Optional[str], now: datetime) -> tuple[dict[str, Any], Optional[str]]:
    """The next alarm state and the message to send now (or None)."""
    ts = now.timestamp()
    if issue is None:
        msg = "Back to normal: IBKR data is flowing again." if state.get("alerted") else None
        return {}, msg
    seen = int(state.get("seen", 0)) + 1
    new = {"issue": issue, "seen": seen, "since": state.get("since", ts), "alerted": state.get("alerted"),
           "last_sent": state.get("last_sent")}
    if seen >= CONFIRM_CHECKS and (not state.get("alerted") or ts - float(state.get("last_sent") or 0) >= REMIND_S):
        new.update(alerted=True, last_sent=ts)
        return new, issue
    return new, None


def _get(url: str, token: str, timeout: float = 8.0) -> Optional[dict[str, Any]]:
    try:
        req = Request(url, headers={"X-API-Token": token})
        with build_opener(ProxyHandler({})).open(req, timeout=timeout) as r:
            return json.loads(r.read(2_000_000))
    except Exception:  # noqa: BLE001 - not answering is itself the finding
        return None


def send(message: str, topic: str, run: Callable[..., Any] = subprocess.run) -> None:
    title = "Options platform"
    try:
        run(["osascript", "-e", f"display notification {json.dumps(message)} with title {json.dumps(title)}"],
            timeout=10, check=False, capture_output=True)
    except Exception:  # noqa: BLE001
        pass
    if topic:
        try:
            run(["curl", "-fsS", "-m", "10", "-H", f"Title: {title}", "-d", message, f"https://ntfy.sh/{topic}"],
                timeout=15, check=False, capture_output=True)
        except Exception:  # noqa: BLE001
            pass


def main(now: Optional[datetime] = None, get: Callable[..., Optional[dict[str, Any]]] = _get,
         notify: Callable[[str, str], None] = send, data: Path = DATA) -> Optional[str]:
    now = now or datetime.now(timezone.utc)
    cfg = read_config(data / "config.env")
    if (data / "server-paused").exists():
        return None                       # the owner stopped the platform on purpose
    base = f"http://127.0.0.1:{cfg.get('OPTPLAT_PORT', '8800')}"
    token = cfg.get("OPTPLAT_API_TOKEN", "")
    status = get(base + "/api/engine/status", token)
    feed = get(base + "/api/data-feed", token) if status is not None else None
    path = data / "feed_alarm.json"
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        state = {}
    state, msg = step(state, problem(status, feed, now), now)
    try:
        path.write_text(json.dumps(state))
    except OSError:
        pass
    if msg:
        notify(msg, cfg.get("OPTPLAT_ALERT_NTFY_TOPIC", ""))
    return msg


if __name__ == "__main__":
    main()
