"""SQLite persistence: market data, signals, orders, positions, ledger, trades, key-value state.

One database holds exactly one data origin ('real' or 'synthetic'); mixing is refused.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .models import Candle

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS candles (inst_id TEXT, bar TEXT, ts_ms INTEGER, o REAL, h REAL, l REAL, c REAL,
    vol_coin REAL, PRIMARY KEY (inst_id, bar, ts_ms));
CREATE TABLE IF NOT EXISTS gex_snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, coin TEXT, ts_ms INTEGER,
    source TEXT, scenario TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS market_snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, inst_id TEXT, ts_ms INTEGER,
    payload TEXT);
CREATE TABLE IF NOT EXISTS signals (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER, coin TEXT,
    strategy TEXT, action TEXT, score REAL, payload TEXT);
CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, status TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS positions (id TEXT PRIMARY KEY, status TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER, position_id TEXT,
    kind TEXT, amount REAL, note TEXT);
CREATE TABLE IF NOT EXISTS trades (position_id TEXT PRIMARY KEY, coin TEXT, strategy TEXT, side TEXT,
    signal_ts_ms INTEGER, entry_ts_ms INTEGER, exit_ts_ms INTEGER, entry_px REAL, exit_px REAL, qty REAL,
    gross REAL, fees REAL, funding REAL, slippage REAL, net REAL, regime TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS funding_applied (position_id TEXT, funding_time_ms INTEGER,
    PRIMARY KEY (position_id, funding_time_ms));
"""


class Store:
    def __init__(self, path: str | Path, data_origin: str = "real"):
        if data_origin not in ("real", "synthetic"):
            raise ValueError("data_origin must be 'real' or 'synthetic'")
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)
        existing = self.get("data_origin")
        if existing is None:
            self.set("data_origin", data_origin)
        elif existing != data_origin:
            raise ValueError(f"database holds '{existing}' data; refusing to mix with '{data_origin}'")
        self.data_origin = data_origin

    # key-value ---------------------------------------------------------------------------------
    def get(self, k: str, default=None):
        row = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, k: str, v) -> None:
        self.db.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                        (k, json.dumps(v)))
        self.db.commit()

    # market data -------------------------------------------------------------------------------
    def save_candles(self, inst_id: str, bar: str, candles: list[Candle]) -> None:
        self.db.executemany(
            "INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)",
            [(inst_id, bar, c.ts_ms, c.open, c.high, c.low, c.close, c.vol_coin) for c in candles if c.confirmed])
        self.db.commit()

    def load_candles(self, inst_id: str, bar: str, limit: int = 500) -> list[Candle]:
        rows = self.db.execute("SELECT ts_ms,o,h,l,c,vol_coin FROM candles WHERE inst_id=? AND bar=? "
                               "ORDER BY ts_ms DESC LIMIT ?", (inst_id, bar, limit)).fetchall()
        return [Candle(*r) for r in reversed(rows)]

    def save_gex(self, coin: str, ts_ms: int, source: str, scenario: str, payload: dict) -> None:
        self.db.execute("INSERT INTO gex_snapshots(coin,ts_ms,source,scenario,payload) VALUES(?,?,?,?,?)",
                        (coin, ts_ms, source, scenario, json.dumps(payload)))
        self.db.commit()

    def save_market_snapshot(self, inst_id: str, ts_ms: int, payload: dict) -> None:
        self.db.execute("INSERT INTO market_snapshots(inst_id,ts_ms,payload) VALUES(?,?,?)",
                        (inst_id, ts_ms, json.dumps(payload)))
        self.db.commit()

    def save_signal(self, ts_ms: int, coin: str, strategy: str, action: str, score: float | None,
                    payload: dict) -> None:
        self.db.execute("INSERT INTO signals(ts_ms,coin,strategy,action,score,payload) VALUES(?,?,?,?,?,?)",
                        (ts_ms, coin, strategy, action, score, json.dumps(payload)))
        self.db.commit()

    # trading state -----------------------------------------------------------------------------
    def upsert(self, table: str, id_: str, status: str, payload: dict) -> None:
        assert table in ("orders", "positions")
        self.db.execute(f"INSERT INTO {table}(id,status,payload) VALUES(?,?,?) "
                        "ON CONFLICT(id) DO UPDATE SET status=excluded.status, payload=excluded.payload",
                        (id_, status, json.dumps(payload)))
        self.db.commit()

    def load_active(self, table: str, statuses: tuple[str, ...]) -> list[dict]:
        assert table in ("orders", "positions")
        q = ",".join("?" * len(statuses))
        rows = self.db.execute(f"SELECT payload FROM {table} WHERE status IN ({q})", statuses).fetchall()
        return [json.loads(r[0]) for r in rows]

    def add_ledger(self, ts_ms: int, position_id: str, kind: str, amount: float, note: str = "") -> None:
        self.db.execute("INSERT INTO ledger(ts_ms,position_id,kind,amount,note) VALUES(?,?,?,?,?)",
                        (ts_ms, position_id, kind, amount, note))
        self.db.commit()

    def ledger_sum(self, start_ms: int | None = None, end_ms: int | None = None) -> float:
        q, args = "SELECT COALESCE(SUM(amount),0) FROM ledger WHERE 1=1", []
        if start_ms is not None:
            q += " AND ts_ms>=?"; args.append(start_ms)
        if end_ms is not None:
            q += " AND ts_ms<?"; args.append(end_ms)
        return float(self.db.execute(q, args).fetchone()[0])

    def funding_mark(self, position_id: str, funding_time_ms: int) -> bool:
        """True if newly marked (i.e. funding not yet applied)."""
        cur = self.db.execute("INSERT OR IGNORE INTO funding_applied VALUES(?,?)", (position_id, funding_time_ms))
        self.db.commit()
        return cur.rowcount == 1

    def save_trade(self, t: dict) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (t["position_id"], t["coin"], t["strategy"], t["side"], t["signal_ts_ms"], t["entry_ts_ms"],
             t["exit_ts_ms"], t["entry_px"], t["exit_px"], t["qty"], t["gross"], t["fees"], t["funding"],
             t["slippage"], t["net"], t["regime"], json.dumps(t)))
        self.db.commit()

    def load_trades(self) -> list[dict]:
        rows = self.db.execute("SELECT payload FROM trades ORDER BY exit_ts_ms").fetchall()
        return [json.loads(r[0]) for r in rows]

    def close(self) -> None:
        self.db.close()
