from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def db_immediate():
    """写路径专用：BEGIN IMMEDIATE 立即取 RESERVED 写锁。

    让「读闸门 → 改闩态/物化」在持有写锁期间原子完成，
    杜绝两个写者都基于旧快照通过闸门（写偏/重复恢复）。
    isolation_level=None 改为手工事务，避免 sqlite3 隐式 BEGIN 冲突。
    """
    conn = connect()
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    return column in cols


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          timeout_sec INTEGER NOT NULL DEFAULT 8,
          latch_state TEXT NOT NULL DEFAULT '开闩',
          feed_generation INTEGER NOT NULL DEFAULT 1,
          last_feed_at TEXT,
          note TEXT
        );
        CREATE TABLE IF NOT EXISTS feed_ticks (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          generation INTEGER NOT NULL,
          at TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT '人工',
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS latch_events (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          action TEXT NOT NULL,
          generation INTEGER NOT NULL,
          at TEXT NOT NULL,
          detail TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS reset_windows (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closes_at TEXT,
          forbid_write INTEGER NOT NULL DEFAULT 1,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS write_attempts (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          payload TEXT NOT NULL,
          result TEXT NOT NULL,
          at TEXT NOT NULL,
          note TEXT,
          code TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS miss_ledgers (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          detail TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );

        -- 对读屏闩投影桶：读侧物化，允许脏/滞后，绝不参与臂A写闸判定
        CREATE TABLE IF NOT EXISTS latch_projection (
          board_id INTEGER PRIMARY KEY,
          latch_state TEXT NOT NULL,
          generation INTEGER NOT NULL,
          version INTEGER NOT NULL DEFAULT 0,
          dirty INTEGER NOT NULL DEFAULT 0,
          source TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        -- 页灯缺口台账：投影与页灯分歧即挂账，纠偏后置已核，全程可核
        CREATE TABLE IF NOT EXISTS projection_gaps (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT '待核',
          page_latch TEXT NOT NULL,
          projection_latch TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          detail TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        -- 投影物化/刷投影/纠偏/脏回滚事件痕
        CREATE TABLE IF NOT EXISTS projection_event_log (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          from_state TEXT,
          to_state TEXT,
          gap_id INTEGER,
          at TEXT NOT NULL,
          detail TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        """
    )
    # 老库迁移：写口拒写码列
    if not _has_column(conn, "write_attempts", "code"):
        conn.execute("ALTER TABLE write_attempts ADD COLUMN code TEXT")
    conn.commit()
