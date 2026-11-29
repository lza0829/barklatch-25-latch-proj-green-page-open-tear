"""共享测试夹具：每个用例一个全新临时库 + TestClient + 直连辅助。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

_tmpdir = tempfile.mkdtemp(prefix="barklatch-test-")
# 测试库放 overlay（/tmp）而非 9p 挂载，避免文件锁退避拖慢；应用数据仍在 /workspace/data
_db_path = str(Path(_tmpdir) / "test.db")
os.environ["BARKLATCH_DB"] = _db_path

from fastapi.testclient import TestClient  # noqa: E402

from app.db import connect, db, init_schema  # noqa: E402
from app.main import app  # noqa: E402
from app.services.projection import backfill_projections  # noqa: E402
from app.services.latch_authority import OPEN, TRIPPED  # noqa: E402


def _reset_db() -> None:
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
        boards = [
            ("北廊传感板-A", 8, OPEN, 1, now, "主传感"),
            ("北廊传感板-B", 10, OPEN, 1, now, "备传感"),
            ("南仓执行板-1", 6, OPEN, 1, now, "执行环"),
        ]
        for name, timeout, latch, gen, last, note in boards:
            conn.execute(
                "INSERT INTO boards(name, timeout_sec, latch_state, feed_generation, last_feed_at, note)"
                " VALUES (?,?,?,?,?,?)",
                (name, timeout, latch, gen, last, note),
            )
        for bid in (1, 2, 3):
            conn.execute(
                "INSERT INTO feed_ticks(board_id, generation, at, source) VALUES (?,?,?,?)",
                (bid, 1, now, "种子"),
            )
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?), (?, ?), (?, ?)",
            ("default_timeout_sec", "8", "reset_window_sec", "20", "miss_auto_open", "1"),
        )
        backfill_projections(conn)


@pytest.fixture()
def client():
    _reset_db()
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def fresh_conn():
    """给并发/抢锁用例用的独立连接（每个调用方各自 open/close）。"""
    _reset_db()
    yield connect
    # 连接由用例自己关闭


def page_state(client, board_id: int = 1) -> str:
    return next(b["latch_state"] for b in client.get("/api/板卡").json() if b["id"] == board_id)


def proj_state(client, board_id: int = 1) -> str:
    rows = client.get("/api/投影桶").json()
    return next(p["latch_state"] for p in rows if p["board_id"] == board_id)


def open_gaps(client, board_id: int = 1):
    return [g for g in client.get(f"/api/投影缺口?board_id={board_id}").json() if g["status"] == "待核"]


def decide(client, board_id: int = 1) -> dict:
    return client.get(f"/api/对读/判定/{board_id}").json()
