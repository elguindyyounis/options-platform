"""SQLite persistence for orders, an append-only audit log and small key/value state."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from .models import Order, OrderState, Quote, TERMINAL_STATES, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    idem_key TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    order_id TEXT,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS state (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    as_of TEXT NOT NULL,
    source TEXT NOT NULL,
    fictional INTEGER NOT NULL,
    timestamp_verified INTEGER NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS data_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    symbol TEXT NOT NULL,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL,
    count INTEGER NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_data_issues_ts ON data_issues(ts);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    symbol TEXT NOT NULL,
    kind TEXT NOT NULL,
    disposition TEXT NOT NULL,
    contract TEXT NOT NULL,
    strategy TEXT NOT NULL,
    ref_price REAL,
    order_id TEXT,
    fictional INTEGER NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_decisions_ts ON decisions(ts);
CREATE TABLE IF NOT EXISTS equity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    equity REAL NOT NULL,
    cash REAL NOT NULL,
    open_premium REAL NOT NULL,
    fictional INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_equity_ts ON equity(ts);
CREATE TABLE IF NOT EXISTS scan_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    fictional INTEGER NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lane_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lane TEXT NOT NULL,
    symbol TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    entry_price REAL NOT NULL,
    quantity INTEGER NOT NULL,
    open_payload TEXT NOT NULL,
    closed_at TEXT,
    exit_price REAL,
    close_reason TEXT,
    close_payload TEXT,
    fictional INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lane_trades_lane ON lane_trades(lane, id);
CREATE TABLE IF NOT EXISTS unusual_history (
    day TEXT NOT NULL,
    contract TEXT NOT NULL,
    fictional INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (day, contract, fictional)
);
CREATE TABLE IF NOT EXISTS tracker_marks (
    contract TEXT NOT NULL,
    sighted_day TEXT NOT NULL,
    horizon INTEGER NOT NULL,
    fictional INTEGER NOT NULL,
    observed_day TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (contract, sighted_day, horizon, fictional)
);
CREATE TABLE IF NOT EXISTS shadow_follows (
    contract TEXT NOT NULL,
    followed_day TEXT NOT NULL,
    fictional INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (contract, followed_day, fictional)
);
CREATE TABLE IF NOT EXISTS shadow_points (
    contract TEXT NOT NULL,
    followed_day TEXT NOT NULL,
    fictional INTEGER NOT NULL,
    ts TEXT NOT NULL,
    observed_day TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (contract, followed_day, fictional, ts)
);
CREATE TABLE IF NOT EXISTS agent_weights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    agent TEXT NOT NULL,
    weight REAL NOT NULL,
    n INTEGER NOT NULL,
    accuracy REAL,
    fictional INTEGER NOT NULL,
    note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hypotheses (
    id TEXT PRIMARY KEY,
    registered_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hypothesis_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id TEXT NOT NULL,
    evaluated_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_symbol_time ON snapshots(symbol, recorded_at);
CREATE INDEX IF NOT EXISTS idx_snapshots_recorded ON snapshots(recorded_at);
CREATE TABLE IF NOT EXISTS market_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TEXT NOT NULL,
    symbol TEXT NOT NULL,
    underlying REAL NOT NULL,
    closes TEXT NOT NULL,
    as_of TEXT NOT NULL,
    source TEXT NOT NULL,
    timestamp_verified INTEGER NOT NULL,
    fictional INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_market_snapshots_symbol_rec ON market_snapshots(symbol, recorded_at);
CREATE TABLE IF NOT EXISTS market_quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER,
    recorded_at TEXT NOT NULL,
    underlying TEXT NOT NULL,
    expiry TEXT NOT NULL,
    right TEXT NOT NULL,
    strike REAL NOT NULL,
    bid REAL NOT NULL,
    ask REAL NOT NULL,
    volume INTEGER,
    open_interest INTEGER,
    iv REAL,
    as_of TEXT NOT NULL,
    source TEXT NOT NULL,
    timestamp_verified INTEGER NOT NULL,
    fictional INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_market_quotes_rec ON market_quotes(recorded_at);
CREATE INDEX IF NOT EXISTS idx_market_quotes_snap ON market_quotes(snapshot_id);
CREATE TABLE IF NOT EXISTS intraday_bars (
    symbol TEXT NOT NULL,
    ts TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL NOT NULL,
    fictional INTEGER NOT NULL,
    PRIMARY KEY (symbol, ts, fictional)
);
CREATE TABLE IF NOT EXISTS kronos_forecasts (
    symbol TEXT NOT NULL,
    origin_ts TEXT NOT NULL,
    made_at TEXT NOT NULL,
    last_close REAL NOT NULL,
    pred_close REAL NOT NULL,
    horizon_bars INTEGER NOT NULL,
    context_bars INTEGER NOT NULL,
    model TEXT NOT NULL,
    fictional INTEGER NOT NULL,
    PRIMARY KEY (symbol, origin_ts, fictional)
);
"""


class Store:
    def __init__(self, path: str = ":memory:", *, read_only: bool = False) -> None:
        if read_only:
            # For analysis tools: the file cannot be modified through this handle, and no tables are created.
            uri = Path(path).resolve().as_uri() + "?mode=ro"
            self._db = sqlite3.connect(uri, uri=True, check_same_thread=False)
        else:
            self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        if not read_only:
            with self._lock:
                self._db.executescript(SCHEMA)
                self._db.commit()

    # ---- orders -------------------------------------------------------
    def insert_order(self, order: Order) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO orders (id, idem_key, state, payload, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (
                    order.id,
                    order.intent.idempotency_key,
                    order.state.value,
                    json.dumps(order.to_dict()),
                    order.created_at.isoformat(),
                    order.updated_at.isoformat(),
                ),
            )
            self._db.commit()

    def save_order(self, order: Order) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE orders SET state=?, payload=?, updated_at=? WHERE id=?",
                (order.state.value, json.dumps(order.to_dict()), order.updated_at.isoformat(), order.id),
            )
            self._db.commit()

    def get_order(self, order_id: str) -> Optional[Order]:
        with self._lock:
            row = self._db.execute("SELECT payload FROM orders WHERE id=?", (order_id,)).fetchone()
        return Order.from_dict(json.loads(row["payload"])) if row else None

    def get_by_key(self, idem_key: str) -> Optional[Order]:
        with self._lock:
            row = self._db.execute("SELECT payload FROM orders WHERE idem_key=?", (idem_key,)).fetchone()
        return Order.from_dict(json.loads(row["payload"])) if row else None

    # The paper account's current start (account.py): orders and equity points before it belong to an earlier account.
    # None means the account was never restarted, so everything counts. Set once at startup.
    account_since: Optional[str] = None

    def list_orders(self, *, open_only: bool = False, limit: int = 200, all_history: bool = False) -> list[Order]:
        since = None if all_history else self.account_since
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM orders" + (" WHERE created_at>=?" if since else "") + " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                ((since, limit) if since else (limit,)),
            ).fetchall()
        orders = [Order.from_dict(json.loads(r["payload"])) for r in rows]
        if open_only:
            orders = [o for o in orders if o.state not in TERMINAL_STATES]
        return orders

    # ---- audit --------------------------------------------------------
    def audit(self, kind: str, order_id: Optional[str], payload: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO audit (ts, kind, order_id, payload) VALUES (?,?,?,?)",
                (utcnow().isoformat(), kind, order_id, json.dumps(payload, default=str)),
            )
            self._db.commit()

    def audit_events(self, order_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self._lock:
            if order_id:
                rows = self._db.execute(
                    "SELECT ts, kind, order_id, payload FROM audit WHERE order_id=? ORDER BY id", (order_id,)
                ).fetchall()
            else:
                rows = self._db.execute("SELECT ts, kind, order_id, payload FROM audit ORDER BY id").fetchall()
        return [
            {"ts": r["ts"], "kind": r["kind"], "order_id": r["order_id"], "payload": json.loads(r["payload"])}
            for r in rows
        ]

    def audit_for_key(self, key: str) -> list[dict[str, Any]]:
        """IBKR mirror events for one order, which are filed by its idempotency key, not its id (display only)."""
        if not key:
            return []
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, kind, order_id, payload FROM audit WHERE kind LIKE 'ibkr_mirror%' AND payload LIKE ? ORDER BY id",
                ("%" + key.replace("%", "") + "%",),
            ).fetchall()
        out = [{"ts": r["ts"], "kind": r["kind"], "order_id": r["order_id"], "payload": json.loads(r["payload"])} for r in rows]
        return [e for e in out if isinstance(e["payload"], dict) and e["payload"].get("idempotency_key") == key]

    # ---- recorded market snapshots -----------------------------------
    def record_snapshot(
        self,
        symbol: str,
        recorded_at: datetime,
        as_of: datetime,
        source: str,
        fictional: bool,
        timestamp_verified: bool,
        payload: dict[str, Any],
    ) -> None:
        """Append one observed snapshot. Rows are never updated; `fictional` keeps made-up data separable."""
        with self._lock:
            self._db.execute(
                "INSERT INTO snapshots (symbol, recorded_at, as_of, source, fictional, timestamp_verified, payload)"
                " VALUES (?,?,?,?,?,?,?)",
                (
                    symbol,
                    recorded_at.isoformat(),
                    as_of.isoformat(),
                    source,
                    int(fictional),
                    int(timestamp_verified),
                    json.dumps(payload, default=str),
                ),
            )
            self._db.commit()

    def list_snapshots(
        self,
        symbol: Optional[str] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        include_fictional: bool = False,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Oldest first, so a replay can walk them in order. Fictional rows only when asked for."""
        where, args = [], []  # type: list[str], list[Any]
        if symbol:
            where.append("symbol=?")
            args.append(symbol)
        if since:
            where.append("recorded_at>=?")
            args.append(since.isoformat())
        if until:
            where.append("recorded_at<?")
            args.append(until.isoformat())
        if not include_fictional:
            where.append("fictional=0")
        sql = "SELECT * FROM snapshots" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY recorded_at, id LIMIT ?"
        with self._lock:
            rows = self._db.execute(sql, (*args, max(1, min(limit, 100_000)))).fetchall()
        return [
            {
                "id": r["id"],
                "symbol": r["symbol"],
                "recorded_at": r["recorded_at"],
                "as_of": r["as_of"],
                "source": r["source"],
                "fictional": bool(r["fictional"]),
                "timestamp_verified": bool(r["timestamp_verified"]),
                "payload": json.loads(r["payload"]),
            }
            for r in rows
        ]

    def prune_snapshots(self, before: datetime) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM snapshots WHERE recorded_at<?", (before.isoformat(),))
            self._db.commit()
            return cur.rowcount

    def snapshot_stats(self) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(fictional), 0) AS fake, MIN(recorded_at) AS oldest,"
                " MAX(recorded_at) AS newest FROM snapshots"
            ).fetchone()
        n, fake = int(row["n"]), int(row["fake"])
        return {"total": n, "real": n - fake, "fictional": fake, "oldest": row["oldest"], "newest": row["newest"]}

    # ---- equity curve ------------------------------------------------
    def record_equity(self, ts: datetime, equity: float, cash: float, open_premium: float, fictional: bool) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO equity (ts, equity, cash, open_premium, fictional) VALUES (?,?,?,?,?)",
                (ts.isoformat(), equity, cash, open_premium, int(fictional)),
            )
            self._db.commit()

    def list_equity(self, limit: int = 500, fictional: Optional[bool] = None, all_history: bool = False) -> list[dict[str, Any]]:
        """The newest `limit` points, returned oldest first. `fictional` keeps made-up and real curves apart; points from
        before the account's current start are left out unless `all_history`."""
        where, args_l = [], []  # type: list[str], list[Any]
        if fictional is not None:
            where.append("fictional=?"); args_l.append(int(fictional))
        if self.account_since and not all_history:
            where.append("ts>=?"); args_l.append(self.account_since)
        sql = "SELECT * FROM equity" + (" WHERE " + " AND ".join(where) if where else "")
        args: tuple[Any, ...] = tuple(args_l)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY ts DESC, id DESC LIMIT ?", (*args, max(1, min(limit, 5000)))).fetchall()
        return [{"ts": r["ts"], "equity": r["equity"], "cash": r["cash"], "open_premium": r["open_premium"],
                 "fictional": bool(r["fictional"])} for r in reversed(rows)]

    def prune_equity(self, before: datetime) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM equity WHERE ts<?", (before.isoformat(),))
            self._db.commit()
            return cur.rowcount

    # ---- scanner results (most-active names, unusual option activity): the newest per data kind is the live one ----
    def record_scan(self, ts: datetime, fictional: bool, payload: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute("INSERT INTO scan_results (ts, fictional, payload) VALUES (?,?,?)",
                             (ts.isoformat(), int(fictional), json.dumps(payload, default=str)))
            self._db.execute("DELETE FROM scan_results WHERE id NOT IN (SELECT id FROM scan_results ORDER BY id DESC LIMIT 200)")
            self._db.commit()

    def latest_scan(self, fictional: bool) -> Optional[dict[str, Any]]:
        with self._lock:
            r = self._db.execute("SELECT payload FROM scan_results WHERE fictional=? ORDER BY id DESC LIMIT 1",
                                 (int(fictional),)).fetchone()
        return json.loads(r["payload"]) if r else None

    def scan_history(self, fictional: bool, limit: int = 200) -> list[dict[str, Any]]:
        """Stored scans, oldest first (the store keeps the newest 200)."""
        with self._lock:
            rows = self._db.execute("SELECT payload FROM scan_results WHERE fictional=? ORDER BY id DESC LIMIT ?",
                                    (int(fictional), max(1, min(limit, 200)))).fetchall()
        return [json.loads(r["payload"]) for r in reversed(rows)]

    # ---- unusual option contracts, remembered by New York trading day so the next day can confirm them ----
    def record_unusual(self, day: str, fictional: bool, rows: list[dict[str, Any]]) -> None:
        """Keep the highest-volume sighting of each contract for the day (volume only grows through the session)."""
        with self._lock:
            for r in rows:
                cur = self._db.execute("SELECT payload FROM unusual_history WHERE day=? AND contract=? AND fictional=?",
                                       (day, r["contract"], int(fictional))).fetchone()
                if cur and json.loads(cur["payload"]).get("volume", 0) >= r["volume"]:
                    continue
                self._db.execute("INSERT OR REPLACE INTO unusual_history (day, contract, fictional, symbol, payload) VALUES (?,?,?,?,?)",
                                 (day, r["contract"], int(fictional), r["symbol"], json.dumps(r, default=str)))
            self._db.execute("DELETE FROM unusual_history WHERE day < date(?, '-60 day')", (day,))  # the tracker watches flags for 50 days
            self._db.commit()

    def unusual_before(self, day: str, fictional: bool) -> dict[str, dict[str, Any]]:
        """The newest earlier sighting of every contract, keyed by contract, each with its day."""
        with self._lock:
            rows = self._db.execute("SELECT day, contract, payload FROM unusual_history WHERE day < ? AND fictional=? ORDER BY day",
                                    (day, int(fictional))).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            out[r["contract"]] = {**json.loads(r["payload"]), "day": r["day"]}
        return out

    def unusual_sightings(self, symbol: Optional[str], since_day: str, before_day: str, fictional: bool) -> list[dict[str, Any]]:
        """Every unusual sighting from since_day up to (not including) before_day, oldest first, each with its day."""
        sql = "SELECT day, contract, payload FROM unusual_history WHERE fictional=? AND day>=? AND day<?"
        args: list[Any] = [int(fictional), since_day, before_day]
        if symbol is not None:
            sql += " AND symbol=?"
            args.append(symbol)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY day", args).fetchall()
        return [{**json.loads(r["payload"]), "day": r["day"]} for r in rows]

    def record_tracker_mark(self, contract: str, sighted_day: str, horizon: int, fictional: bool, observed_day: str, payload: dict[str, Any]) -> bool:
        with self._lock:
            cur = self._db.execute("INSERT OR IGNORE INTO tracker_marks (contract, sighted_day, horizon, fictional, observed_day, payload)"
                                   " VALUES (?,?,?,?,?,?)", (contract, sighted_day, horizon, int(fictional), observed_day, json.dumps(payload, default=str)))
            self._db.execute("DELETE FROM tracker_marks WHERE sighted_day < date(?, '-400 day')", (observed_day,))
            self._db.commit()
            return cur.rowcount == 1

    def tracker_marks(self, fictional: bool) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT payload FROM tracker_marks WHERE fictional=? ORDER BY sighted_day, horizon", (int(fictional),)).fetchall()
        return [json.loads(r["payload"]) for r in rows]

    # ---- shadow book: followed candidates and their bid paths (research only) ----
    def record_shadow_follow(self, contract: str, day: str, fictional: bool, payload: dict[str, Any]) -> bool:
        with self._lock:
            cur = self._db.execute("INSERT OR IGNORE INTO shadow_follows (contract, followed_day, fictional, symbol, payload) VALUES (?,?,?,?,?)",
                                   (contract, day, int(fictional), payload["symbol"], json.dumps(payload, default=str)))
            self._db.execute("DELETE FROM shadow_follows WHERE followed_day < date(?, '-120 day')", (day,))
            self._db.execute("DELETE FROM shadow_points WHERE followed_day < date(?, '-120 day')", (day,))
            self._db.commit()
            return cur.rowcount == 1

    def tag_shadow_follow(self, contract: str, day: str, fictional: bool, tag: dict[str, Any]) -> bool:
        """Add a strategy tag to ``chosen_by`` of an existing follow (the same strategy and day is stored once, first rank wins)."""
        with self._lock:
            row = self._db.execute("SELECT payload FROM shadow_follows WHERE contract=? AND followed_day=? AND fictional=?", (contract, day, int(fictional))).fetchone()
            if row is None:
                return False
            payload = json.loads(row["payload"])
            tags = payload.setdefault("chosen_by", [])
            if any(t.get("strategy") == tag.get("strategy") for t in tags):
                return False
            tags.append(tag)
            self._db.execute("UPDATE shadow_follows SET payload=? WHERE contract=? AND followed_day=? AND fictional=?", (json.dumps(payload, default=str), contract, day, int(fictional)))
            self._db.commit()
            return True

    def record_shadow_point(self, contract: str, followed_day: str, fictional: bool, ts: str, observed_day: str, payload: dict[str, Any]) -> bool:
        with self._lock:
            cur = self._db.execute("INSERT OR IGNORE INTO shadow_points (contract, followed_day, fictional, ts, observed_day, payload) VALUES (?,?,?,?,?,?)",
                                   (contract, followed_day, int(fictional), ts, observed_day, json.dumps(payload, default=str)))
            self._db.commit()
            return cur.rowcount == 1

    def shadow_follows(self, symbol: str, today: str, fictional: bool) -> list[dict[str, Any]]:
        """Followed contracts of one underlying that are still inside the 30 trading day window (about 50 calendar days)."""
        with self._lock:
            rows = self._db.execute("SELECT followed_day, payload FROM shadow_follows WHERE fictional=? AND symbol=? AND followed_day>=date(?, '-50 day')",
                                    (int(fictional), symbol, today)).fetchall()
        return [{**json.loads(r["payload"]), "followed_day": r["followed_day"]} for r in rows]

    def shadow_observed_days(self, symbol: str, fictional: bool) -> dict[tuple[str, str], set[str]]:
        with self._lock:
            rows = self._db.execute("SELECT p.contract, p.followed_day, p.observed_day FROM shadow_points p JOIN shadow_follows f "
                                    "ON f.contract=p.contract AND f.followed_day=p.followed_day AND f.fictional=p.fictional "
                                    "WHERE p.fictional=? AND f.symbol=?", (int(fictional), symbol)).fetchall()
        out: dict[tuple[str, str], set[str]] = {}
        for r in rows:
            out.setdefault((r["contract"], r["followed_day"]), set()).add(r["observed_day"])
        return out

    def shadow_all_follows(self, fictional: bool) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT followed_day, payload FROM shadow_follows WHERE fictional=? ORDER BY followed_day", (int(fictional),)).fetchall()
        return [{**json.loads(r["payload"]), "followed_day": r["followed_day"]} for r in rows]

    def shadow_all_points(self, fictional: bool) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT contract, followed_day, ts, observed_day, payload FROM shadow_points WHERE fictional=? ORDER BY followed_day, ts",
                                    (int(fictional),)).fetchall()
        return [{**json.loads(r["payload"]), "contract": r["contract"], "followed_day": r["followed_day"], "ts": r["ts"], "observed_day": r["observed_day"]} for r in rows]

    def unusual_streak(self, day: str, fictional: bool, contract: str) -> int:
        """How many earlier trading days in a row (ending at the newest earlier day) this contract was unusual."""
        with self._lock:
            days = [r["day"] for r in self._db.execute(
                "SELECT day FROM unusual_history WHERE contract=? AND fictional=? AND day<? ORDER BY day DESC",
                (contract, int(fictional), day)).fetchall()]
        return len(days)

    # ---- research lanes that simulate trades outside the options account (the short-term lane) ----
    def lane_open(self, lane: str, symbol: str, ts: datetime, price: float, quantity: int, fictional: bool,
                  payload: dict[str, Any]) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO lane_trades (lane, symbol, opened_at, entry_price, quantity, open_payload, fictional)"
                " VALUES (?,?,?,?,?,?,?)", (lane, symbol, ts.isoformat(), price, quantity, json.dumps(payload, default=str), int(fictional)))
            self._db.commit()
            return int(cur.lastrowid)

    def lane_close(self, trade_id: int, ts: datetime, price: float, reason: str, payload: dict[str, Any]) -> bool:
        with self._lock:
            cur = self._db.execute(
                "UPDATE lane_trades SET closed_at=?, exit_price=?, close_reason=?, close_payload=? WHERE id=? AND closed_at IS NULL",
                (ts.isoformat(), price, reason, json.dumps(payload, default=str), trade_id))
            self._db.commit()
            return cur.rowcount == 1

    def lane_trades(self, lane: str, fictional: bool, limit: int = 300) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM lane_trades WHERE lane=? AND fictional=? ORDER BY id DESC LIMIT ?",
                                    (lane, int(fictional), max(1, min(limit, 2000)))).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["open_payload"] = json.loads(d["open_payload"])
            d["close_payload"] = json.loads(d["close_payload"]) if d["close_payload"] else None
            out.append(d)
        return out

    # ---- learned agent weights: append-only audit trail, the latest row per agent is the live value ----
    def record_agent_weight(self, ts: datetime, agent: str, weight: float, n: int, accuracy: Optional[float],
                            fictional: bool, note: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO agent_weights (ts, agent, weight, n, accuracy, fictional, note) VALUES (?,?,?,?,?,?,?)",
                (ts.isoformat(), agent, weight, n, accuracy, int(fictional), note[:300]))
            self._db.commit()

    def latest_agent_weights(self, fictional: bool) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM agent_weights WHERE fictional=? ORDER BY id", (int(fictional),)).fetchall()
        return {r["agent"]: {"weight": r["weight"], "n": r["n"], "accuracy": r["accuracy"], "ts": r["ts"]} for r in rows}

    def list_agent_weights(self, fictional: bool, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM agent_weights WHERE fictional=? ORDER BY id DESC LIMIT ?",
                                    (int(fictional), max(1, min(limit, 500)))).fetchall()
        return [{"ts": r["ts"], "agent": r["agent"], "weight": r["weight"], "n": r["n"], "accuracy": r["accuracy"],
                 "note": r["note"]} for r in rows]

    # ---- pre-registered hypotheses (append-only: no update, no delete) -
    def register_hypothesis(self, registered_at: datetime, content_hash: str, payload: dict[str, Any]) -> str:
        with self._lock:
            n = self._db.execute("SELECT COUNT(*) FROM hypotheses").fetchone()[0]
            hid = f"H-{n + 1:04d}"
            self._db.execute(
                "INSERT INTO hypotheses (id, registered_at, content_hash, payload) VALUES (?,?,?,?)",
                (hid, registered_at.isoformat(), content_hash, json.dumps({**payload, "id": hid}, sort_keys=True)),
            )
            self._db.commit()
            return hid

    def get_hypothesis(self, hid: str) -> Optional[dict[str, Any]]:
        with self._lock:
            r = self._db.execute("SELECT * FROM hypotheses WHERE id=?", (hid,)).fetchone()
        if r is None:
            return None
        return {"id": r["id"], "registered_at": r["registered_at"], "content_hash": r["content_hash"],
                "payload": json.loads(r["payload"])}

    def list_hypotheses(self) -> list[dict[str, Any]]:
        with self._lock:
            ids = [r["id"] for r in self._db.execute("SELECT id FROM hypotheses ORDER BY id").fetchall()]
        return [h for h in (self.get_hypothesis(i) for i in ids) if h]

    def record_hypothesis_result(
        self, hid: str, evaluated_at: datetime, mode: str, status: str, payload: dict[str, Any]
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO hypothesis_results (hypothesis_id, evaluated_at, mode, status, payload) VALUES (?,?,?,?,?)",
                (hid, evaluated_at.isoformat(), mode, status, json.dumps(payload, default=str)),
            )
            self._db.commit()

    def hypothesis_results(self, hid: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM hypothesis_results WHERE hypothesis_id=? ORDER BY id", (hid,)
            ).fetchall()
        return [{"evaluated_at": r["evaluated_at"], "mode": r["mode"], "status": r["status"],
                 "payload": json.loads(r["payload"])} for r in rows]

    # ---- decision journal --------------------------------------------
    def record_decision(
        self,
        ts: datetime,
        symbol: str,
        kind: str,
        disposition: str,
        contract: str,
        strategy: str,
        ref_price: Optional[float],
        order_id: Optional[str],
        fictional: bool,
        payload: dict[str, Any],
    ) -> int:
        """Append-only. A decision is never edited; outcomes are computed from it later, not written into it."""
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO decisions (ts, symbol, kind, disposition, contract, strategy, ref_price, order_id,"
                " fictional, payload) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (ts.isoformat(), symbol, kind, disposition, contract, strategy, ref_price, order_id, int(fictional),
                 json.dumps(payload, default=str)),
            )
            self._db.commit()
            return int(cur.lastrowid)

    def list_decisions(
        self,
        kind: Optional[str] = None,
        include_fictional: bool = True,
        newest_first: bool = True,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        where, args = [], []  # type: list[str], list[Any]
        if kind:
            where.append("kind=?")
            args.append(kind)
        if not include_fictional:
            where.append("fictional=0")
        sql = "SELECT * FROM decisions" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY ts DESC, id DESC LIMIT ?" if newest_first else " ORDER BY ts, id LIMIT ?"
        with self._lock:
            rows = self._db.execute(sql, (*args, max(1, min(limit, 100_000)))).fetchall()
        return [
            {
                "id": r["id"], "ts": r["ts"], "symbol": r["symbol"], "kind": r["kind"],
                "disposition": r["disposition"], "contract": r["contract"], "strategy": r["strategy"],
                "ref_price": r["ref_price"], "order_id": r["order_id"], "fictional": bool(r["fictional"]),
                "payload": json.loads(r["payload"]),
            }
            for r in rows
        ]

    def first_snapshot_at_or_after(
        self, symbol: str, when: datetime, include_fictional: bool = False
    ) -> Optional[dict[str, Any]]:
        sql = "SELECT * FROM snapshots WHERE symbol=? AND recorded_at>=?" + ("" if include_fictional else " AND fictional=0")
        with self._lock:
            r = self._db.execute(sql + " ORDER BY recorded_at, id LIMIT 1", (symbol, when.isoformat())).fetchone()
        if r is None:
            return None
        return {"id": r["id"], "symbol": r["symbol"], "recorded_at": r["recorded_at"], "fictional": bool(r["fictional"]),
                "payload": json.loads(r["payload"])}

    # ---- data-quality log --------------------------------------------
    def record_data_issue(self, ts: datetime, symbol: str, kind: str, severity: str, count: int, detail: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO data_issues (ts, symbol, kind, severity, count, detail) VALUES (?,?,?,?,?,?)",
                (ts.isoformat(), symbol, kind, severity, int(count), detail[:200]),
            )
            self._db.commit()

    def data_issue_summary(self, since: datetime) -> dict[str, dict[str, Any]]:
        """Per issue kind since `since`: severity, how many times it occurred, and how many rows/cycles it touched."""
        with self._lock:
            rows = self._db.execute(
                "SELECT kind, severity, COUNT(*) AS events, SUM(count) AS items FROM data_issues"
                " WHERE ts>=? GROUP BY kind, severity ORDER BY kind",
                (since.isoformat(),),
            ).fetchall()
        return {r["kind"]: {"severity": r["severity"], "events": int(r["events"]), "items": int(r["items"])} for r in rows}

    def prune_data_issues(self, before: datetime) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM data_issues WHERE ts<?", (before.isoformat(),))
            self._db.commit()
            return cur.rowcount

    # ---- recorded 5-minute bars and Kronos shadow forecasts (research only) ----
    def record_intraday_bars(self, symbol: str, bars: Iterable[Any], fictional: bool, now: Optional[datetime] = None,
                             keep_days: int = 400) -> int:
        """Store completed 5-minute bars (``ts`` = bar start, UTC). A bar already stored is left as it was. Bars older
        than ``keep_days`` before ``now`` are dropped."""
        rows = [(symbol, b.ts.isoformat(), b.open, b.high, b.low, b.close, b.volume, int(fictional)) for b in bars]
        cutoff = ((now or utcnow()) - timedelta(days=keep_days)).isoformat()
        with self._lock:
            cur = self._db.executemany("INSERT OR IGNORE INTO intraday_bars VALUES (?,?,?,?,?,?,?,?)", rows)
            self._db.execute("DELETE FROM intraday_bars WHERE ts < ?", (cutoff,))
            self._db.commit()
            return cur.rowcount

    def intraday_history(self, symbol: str, fictional: bool, limit: int = 400) -> list[dict[str, Any]]:
        """The newest ``limit`` stored bars for a symbol, oldest first."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM intraday_bars WHERE symbol=? AND fictional=? ORDER BY ts DESC LIMIT ?",
                                    (symbol, int(fictional), max(1, min(limit, 5000)))).fetchall()
        return [dict(r) for r in reversed(rows)]

    def intraday_history_since(self, symbol: str, fictional: bool, since: datetime) -> list[dict[str, Any]]:
        """Every stored bar for a symbol from ``since`` on, oldest first (no row cap: the intraday lab reads its whole
        history; storage itself keeps ``record_intraday_bars``' ``keep_days``)."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM intraday_bars WHERE symbol=? AND fictional=? AND ts >= ? ORDER BY ts",
                                    (symbol, int(fictional), since.astimezone(timezone.utc).isoformat())).fetchall()
        return [dict(r) for r in rows]

    def intraday_bar_at(self, symbol: str, ts: datetime, fictional: bool) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._db.execute("SELECT * FROM intraday_bars WHERE symbol=? AND ts=? AND fictional=?",
                                   (symbol, ts.isoformat(), int(fictional))).fetchone()
        return dict(row) if row else None

    def record_kronos_forecast(self, symbol: str, origin_ts: datetime, made_at: datetime, last_close: float,
                               pred_close: float, horizon_bars: int, context_bars: int, model: str, fictional: bool) -> bool:
        with self._lock:
            cur = self._db.execute("INSERT OR IGNORE INTO kronos_forecasts VALUES (?,?,?,?,?,?,?,?,?)",
                                   (symbol, origin_ts.isoformat(), made_at.isoformat(), last_close, pred_close,
                                    horizon_bars, context_bars, model, int(fictional)))
            self._db.commit()
            return cur.rowcount == 1

    def has_kronos_forecast(self, symbol: str, origin_ts: datetime, fictional: bool) -> bool:
        with self._lock:
            row = self._db.execute("SELECT 1 FROM kronos_forecasts WHERE symbol=? AND origin_ts=? AND fictional=?",
                                   (symbol, origin_ts.isoformat(), int(fictional))).fetchone()
        return row is not None

    def kronos_forecasts(self, fictional: bool, limit: int = 20000) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM kronos_forecasts WHERE fictional=? ORDER BY origin_ts LIMIT ?",
                                    (int(fictional), max(1, min(limit, 100000)))).fetchall()
        return [dict(r) for r in rows]

    # ---- key/value state ---------------------------------------------
    def get_state(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._db.execute("SELECT v FROM state WHERE k=?", (key,)).fetchone()
        return row["v"] if row else default

    def set_state(self, key: str, value: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO state (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (key, value),
            )
            self._db.commit()

    # ---- market data recorder ----------------------------------------
    # Raw observations only: what a provider returned, when we recorded it, and where it came from.
    # `as_of` is the provider's claimed time and `timestamp_verified` says whether the venue supplied it.
    def record_market_snapshot(self, snap: Any, *, recorded_at: Optional[datetime] = None) -> int:
        """Persist a MarketSnapshot and its chain rows in one transaction. Returns the snapshot id."""
        rec = (recorded_at or utcnow()).isoformat()
        with self._lock:
            try:
                cur = self._db.execute(
                    "INSERT INTO market_snapshots (recorded_at, symbol, underlying, closes, as_of, source,"
                    " timestamp_verified, fictional) VALUES (?,?,?,?,?,?,?,?)",
                    (rec, snap.symbol, snap.underlying, json.dumps(list(snap.closes)), snap.as_of.isoformat(),
                     snap.source, int(snap.timestamp_verified), int(snap.fictional)),
                )
                snapshot_id = int(cur.lastrowid)
                self._db.executemany(
                    "INSERT INTO market_quotes (snapshot_id, recorded_at, underlying, expiry, right, strike, bid, ask,"
                    " volume, open_interest, iv, as_of, source, timestamp_verified, fictional)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [
                        (snapshot_id, rec, r.contract.underlying, r.contract.expiry.isoformat(), r.contract.right.value,
                         r.contract.strike, r.bid, r.ask, r.volume, r.open_interest, r.iv, snap.as_of.isoformat(),
                         snap.source, int(snap.timestamp_verified), int(snap.fictional))
                        for r in snap.rows
                    ],
                )
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise
        return snapshot_id

    def record_market_quotes(
        self, quotes: Iterable[Quote], *, fictional: bool, recorded_at: Optional[datetime] = None
    ) -> int:
        """Persist standalone quotes (e.g. for held positions). Returns the number stored."""
        rec = (recorded_at or utcnow()).isoformat()
        rows = [
            (rec, q.contract.underlying, q.contract.expiry.isoformat(), q.contract.right.value, q.contract.strike,
             q.bid, q.ask, q.as_of.isoformat(), q.source, int(q.timestamp_verified), int(fictional))
            for q in quotes
        ]
        if not rows:
            return 0
        with self._lock:
            try:
                self._db.executemany(
                    "INSERT INTO market_quotes (snapshot_id, recorded_at, underlying, expiry, right, strike, bid, ask,"
                    " as_of, source, timestamp_verified, fictional) VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?)",
                    rows,
                )
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise
        return len(rows)

    def market_recorder_counts(self) -> dict[str, int]:
        with self._lock:
            snaps = self._db.execute("SELECT COUNT(*) AS n FROM market_snapshots").fetchone()["n"]
            quotes = self._db.execute("SELECT COUNT(*) AS n FROM market_quotes").fetchone()["n"]
        return {"snapshots": snaps, "quotes": quotes}

    def recorded_market_snapshots(self, symbol: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        """Snapshots in recording order (oldest first), each with its chain rows."""
        with self._lock:
            if symbol:
                heads = self._db.execute(
                    "SELECT * FROM market_snapshots WHERE symbol=? ORDER BY id LIMIT ?", (symbol, limit)
                ).fetchall()
            else:
                heads = self._db.execute("SELECT * FROM market_snapshots ORDER BY id LIMIT ?", (limit,)).fetchall()
            out = []
            for h in heads:
                rows = self._db.execute(
                    "SELECT underlying, expiry, right, strike, bid, ask, volume, open_interest, iv"
                    " FROM market_quotes WHERE snapshot_id=? ORDER BY id", (h["id"],)
                ).fetchall()
                out.append({
                    "id": h["id"], "recorded_at": h["recorded_at"], "symbol": h["symbol"],
                    "underlying": h["underlying"], "closes": json.loads(h["closes"]), "as_of": h["as_of"],
                    "source": h["source"], "timestamp_verified": bool(h["timestamp_verified"]),
                    "fictional": bool(h["fictional"]), "rows": [dict(r) for r in rows],
                })
        return out

    def purge_market_data(self, retention_days: int, *, now: Optional[datetime] = None) -> int:
        """Delete recordings older than ``retention_days`` (0 keeps everything). Returns rows removed."""
        if retention_days <= 0:
            return 0
        cutoff = ((now or utcnow()) - timedelta(days=retention_days)).isoformat()
        with self._lock:
            q = self._db.execute("DELETE FROM market_quotes WHERE recorded_at < ?", (cutoff,)).rowcount
            s = self._db.execute("DELETE FROM market_snapshots WHERE recorded_at < ?", (cutoff,)).rowcount
            self._db.commit()
        return q + s


__all__ = ["Store", "OrderState"]
