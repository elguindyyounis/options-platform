"""``python -m optplat.optionsdata run | status | check-day SYMBOL YYYY-MM-DD``. Prints aggregates only."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path
from typing import Optional

from ..feed_alarm import DATA, read_config, send
from ..minute_history import default_root
from .job import BASE_URL, Client, Job, check_day, keep_awake_spawn


def data_root(env: Optional[dict] = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("OPTPLAT_OPTIONSDATA_DIR") or Path(env.get("HOME") or Path.home()) / "OptionsData")


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m optplat.optionsdata")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="one batch (launchd runs this every 15 minutes)")
    sub.add_parser("status", help="aggregates only")
    chk = sub.add_parser("check-day", help="setup test: one day of set A, counted, nothing written")
    chk.add_argument("symbol")
    chk.add_argument("day", type=date.fromisoformat)
    args = ap.parse_args(argv)
    client = Client(os.environ.get("OPTPLAT_THETA_URL", BASE_URL))
    root = data_root()
    if args.cmd == "check-day":
        rep = check_day(client, args.symbol.upper(), args.day, time.monotonic() + 600)
        print(json.dumps(rep, sort_keys=True))
        return 0 if rep["result"] == "PASS" else 1
    if args.cmd == "status":
        try:
            print(json.dumps(json.loads((root / "_status.json").read_text()).get("thetadata"), sort_keys=True))
        except (OSError, ValueError):
            print("null")
        db = root / "thetadata" / "manifest.db"
        if db.exists():
            con = sqlite3.connect(db)
            for ds, n, rows in con.execute("SELECT dataset, COUNT(*), SUM(rows) FROM files GROUP BY dataset"):
                print(f"{ds}: {n} files, {rows} rows")
            con.close()
        return 0
    topic = read_config(DATA / "config.env").get("OPTPLAT_ALERT_NTFY_TOPIC", "")
    job = Job(root, default_root(), client, notify=lambda m: send(m, topic), spawn=keep_awake_spawn)
    out = job.run()
    print(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
