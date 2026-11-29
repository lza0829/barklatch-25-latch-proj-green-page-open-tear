"""抢锁脚本公共件：独立连接、带锁重试、临时库重置。"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

# 允许脚本直跑：把 backend 目录加进 sys.path
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.db import connect, init_schema, db  # noqa: E402
from app.services.projection import backfill_projections  # noqa: E402
from app.services.latch_authority import OPEN  # noqa: E402


def make_db_path() -> str:
    d = tempfile.mkdtemp(prefix="barklatch-race-")
    return str(Path(d) / "race.db")


def reset_db(db_path: str) -> None:
    os.environ["BARKLATCH_DB"] = db_path
    with db() as conn:
        conn.executescript(
            """
            DROP TABLE IF EXISTS projection_event_log;
            DROP TABLE IF EXISTS projection_gaps;
            DROP TABLE IF EXISTS latch_projection;
            DROP TABLE IF EXISTS write_attempts;
            DROP TABLE IF EXISTS miss_ledgers;
            DROP TABLE IF EXISTS reset_windows;
            DROP TABLE IF EXISTS latch_events;
            DROP TABLE IF EXISTS feed_ticks;
            DROP TABLE IF EXISTS events;
            DROP TABLE IF EXISTS settings;
            DROP TABLE IF EXISTS boards;
            """
        )
        init_schema(conn)
        now = "2026-11-29T00:00:00+00:00"
        for bid, name in ((1, "北廊传感板-A"), (2, "北廊传感板-B")):
            conn.execute(
                "INSERT INTO boards(name, timeout_sec, latch_state, feed_generation, last_feed_at, note)"
                " VALUES (?,?,?,?,?,?)",
                (name, 8, OPEN, 1, now, "race"),
            )
            conn.execute(
                "INSERT INTO feed_ticks(board_id, generation, at, source) VALUES (?,?,?,?)",
                (bid, 1, now, "种子"),
            )
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?), (?, ?), (?, ?)",
            ("default_timeout_sec", "8", "reset_window_sec", "20", "miss_auto_open", "1"),
        )
        backfill_projections(conn)


def run_with_lock(fn, *args, retries: int = 50, **kwargs):
    """SQLite 库级写锁串行：BEGIN IMMEDIATE 立即取写锁，遇 busy 退避重试。

    每个调用方独立连接；闸门判定与改写在同一写锁内原子完成，杜绝写偏。
    """
    last = None
    for _ in range(retries):
        conn = connect()
        conn.isolation_level = None
        try:
            conn.execute("BEGIN IMMEDIATE")
            result = fn(conn, *args, **kwargs)
            conn.commit()
            return result
        except sqlite3.OperationalError as exc:  # database is locked / busy
            conn.rollback()
            last = exc
        finally:
            conn.close()
    raise last
