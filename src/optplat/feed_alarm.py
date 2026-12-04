"""Alarm when IBKR data stops during US market hours (owner request 2026-12-01).

Run every 5 minutes by launchd (com.optionsplatform.feedalarm, set up by deploy/setup_unattended_mac.sh):

    python -m optplat.feed_alarm

Reads the local dashboard (the token from config.env, never printed). While the market is open it raises a problem when
the platform does not answer, the IBKR data connection is not connected, or no live IBKR quote arrived for
STALE_QUOTE_S. A problem must be seen on two checks in a row (about 5 minutes) before it alerts, repeats every
REMIND_S while it lasts, and sends "back to normal" once it clears. Alerts go to a Mac notification and, when
OPTPLAT_ALERT_NTFY_TOPIC is set, to the free ntfy phone app (the message holds no account ids or secrets).
It also warns when a day-only simulated trade is still open after its flat time (kind NOT_FLAT_AT_CLOSE in
/api/errors, board B-20261201-3): once per trade, at any hour, and once more when none is left.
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
# 2026-12-03/04 (72-hour test): a Configuration window left open inside IB Gateway stopped it answering the API for a
# whole session while the Gateway still showed "connected". Every data alarm now says how to clear that, since it is
# the one cause the owner can fix in seconds and nothing on the platform can see it.
DIALOG_HINT = (" If IB Gateway shows a Configuration or other dialog window, click Cancel on it: while one is open the"
               " Gateway stops answering.")
# Login fights (owner, 2026-12-01: "it keeps on restarting over and over"): IBKR allows one session per username, so
# when TWS, IBKR Desktop or the phone signs in with the paper username, the Gateway (IBC, ExistingSessionDetectedAction
# =primary) and that app keep kicking each other off. IBC writes these dialogs to the Gateway's log.
FIGHT_WINDOW_S = 1800
FIGHT_MIN = 2
_FIGHT_MARKS = ("Existing session detected; event=Opened", "Re-login is required; event=Opened")
GATEWAY_LOG = "com.optionsplatform.ibgateway.log"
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


def login_fights(log: Path, now_local: datetime, window_s: int = FIGHT_WINDOW_S) -> int:
    """How many times in the last ``window_s`` another app took (or tried to take) the paper login, from IBC's log.
    IBC stamps lines in the Mac's local time: ``2026-12-01 23:08:38:732 IBC: detected dialog entitled: ...``."""
    try:
        with log.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 200_000))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return 0
    n = 0
    for line in lines:
        if not any(m in line for m in _FIGHT_MARKS):
            continue
        try:
            at = datetime.strptime(line[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if 0 <= (now_local - at).total_seconds() <= window_s:
            n += 1
    return n


def problem(status: Optional[dict[str, Any]], feed: Optional[dict[str, Any]], now: datetime,
            fights: int = 0) -> Optional[str]:
    """What is wrong right now, in plain words, or None. ``status`` None means the platform did not answer."""
    if status is None:
        return "The platform is not answering on this Mac."
    if not (status.get("market") or {}).get("open"):
        return None
    if fights >= FIGHT_MIN:
        return (f"Another app took the IBKR paper login {fights} times in the last 30 minutes, so the Gateway keeps "
                "being kicked off. Quit Trader Workstation and sign the paper account out of IBKR Desktop and the "
                "phone app; the Gateway signs itself back in.")
    conn = (feed or {}).get("connection") or {}
    if not conn.get("connected"):
        return f"IBKR data is not connected ({conn.get('state') or 'unknown'}). Check IB Gateway." + DIALOG_HINT
    last = conn.get("last_quote_at")
    try:
        age = (now - datetime.fromisoformat(last)).total_seconds() if last else None
    except (TypeError, ValueError):
        age = None
    if age is None or age > STALE_QUOTE_S:
        mins = "no" if age is None else f"{int(age // 60)} minutes without a"
        return f"IBKR is connected but there has been {mins} live quote during market hours." + DIALOG_HINT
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


def flat_step(state: dict[str, Any], items: list[dict[str, Any]]) -> tuple[dict[str, Any], Optional[str]]:
    """Alarm state and message for day-only trades held past their flat time: each trade is announced once, and the
    all-clear is sent once none is left. ``items`` are the NOT_FLAT_AT_CLOSE items of /api/errors."""
    seen = set(state.get("ids") or [])
    ids = sorted({str(i.get("trade_id")) for i in items})
    new = [i for i in items if str(i.get("trade_id")) not in seen]
    if new:
        msg = ("Not flat at the close: " + "; ".join(str(i.get("error")) for i in new)
               + ". IBKR could not verify a bid to close at. Check IB Gateway; the lane keeps trying.")
    elif not items and seen:
        msg = "Back to flat: no day-only trade is held past its flat time."
    else:
        msg = None
    return ({"ids": ids} if ids else {}), msg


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
    errors = get(base + "/api/errors", token) if status is not None else None
    path = data / "feed_alarm.json"
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        state = {}
    flat = state.pop("flat", {}) if isinstance(state, dict) else {}
    fights = login_fights(data / GATEWAY_LOG, now.astimezone().replace(tzinfo=None))
    state, msg = step(state, problem(status, feed, now, fights), now)
    flat_msg = None
    if errors is not None:  # not answering keeps the last flat state; the feed alarm above already says so
        items = [i for i in (errors.get("other") or []) if isinstance(i, dict) and i.get("kind") == "NOT_FLAT_AT_CLOSE"]
        flat, flat_msg = flat_step(flat, items)
    try:
        path.write_text(json.dumps({**state, "flat": flat} if flat else state))
    except OSError:
        pass
    topic = cfg.get("OPTPLAT_ALERT_NTFY_TOPIC", "")
    for m in (msg, flat_msg):
        if m:
            notify(m, topic)
    return msg or flat_msg


if __name__ == "__main__":
    main()
