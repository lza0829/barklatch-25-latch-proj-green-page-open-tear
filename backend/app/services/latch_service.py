"""扳闩/恢复核心事务（同笔物化）。路由与抢锁脚本共用同一套闸口与回滚语义。

恢复闸拒开不抛异常、不回滚：返回 allowed=False 让事务正常提交，保留“恢复拒开”事件痕。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services.common import emit, now_iso
from app.services import latch_authority as auth
from app.services import projection as pj
from app.services.write_service import GateError


def _setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def trip_latch_tx(conn, board_id: int, reason: str, fault: str | None = None) -> dict:
    b = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    if not b:
        raise KeyError("板不存在")
    if b["latch_state"] == auth.TRIPPED:
        raise GateError("ALREADY_TRIPPED", "已经扳闩", f"页灯={b['latch_state']}")
    now = now_iso()
    gen = b["feed_generation"]
    win_sec = int(_setting(conn, "reset_window_sec", "20"))
    closes = (datetime.now(timezone.utc) + timedelta(seconds=win_sec)).replace(microsecond=0).isoformat()
    try:
        pj.apply_latch_change(conn, board_id, "扳闩", auth.TRIPPED, gen, reason, fault=fault)
    except pj.ProjectionFault:
        # 不在本事务留痕：整笔回滚，审计由路由在独立事务写“脏回滚”
        raise
    conn.execute(
        "INSERT INTO reset_windows(board_id, status, opened_at, closes_at, forbid_write) VALUES (?,?,?,?,1)",
        (board_id, "开窗", now, closes),
    )
    if _setting(conn, "miss_auto_open", "1") == "1":
        conn.execute(
            "INSERT INTO miss_ledgers(board_id, status, opened_at, detail) VALUES (?,?,?,?)",
            (board_id, "待补", now, f"扳闩触发漏喂缺口：{reason}"),
        )
    emit(conn, "扳闩", f"板#{board_id} {reason}，开复位窗{win_sec}s（同事务物化）")
    return {"allowed": True, "board": pj.get_page(conn, board_id),
            "projection": pj.get_projection(conn, board_id)}


def recover_latch_tx(conn, board_id: int, reason: str, fault: str | None = None) -> dict:
    b = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    if not b:
        raise KeyError("板不存在")
    # 恢复外写闸：固定臂 A，只听页灯
    gate = auth.recover_gate(b["latch_state"])
    if gate.code == auth.PAGE_NOT_TRIPPED:
        emit(conn, "恢复拒开", f"板#{board_id} {gate.detail} | {gate.basis}")
        # 不抛异常：让“恢复拒开”事件痕随事务提交，由路由翻译成 409
        return {
            "allowed": False,
            "board": pj.get_page(conn, board_id),
            "projection": pj.get_projection(conn, board_id),
            "gate": gate.as_dict(),
        }
    now = now_iso()
    new_gen = b["feed_generation"] + 1
    try:
        pj.apply_latch_change(conn, board_id, "恢复", auth.OPEN, new_gen,
                              reason or "人工恢复", fault=fault)
    except pj.ProjectionFault:
        raise
    conn.execute(
        "UPDATE reset_windows SET status='关窗', closes_at=? WHERE board_id=? AND status='开窗'",
        (now, board_id),
    )
    emit(conn, "恢复", f"板#{board_id} 世代→{new_gen}（同事务物化，臂A页灯闸）")
    return {
        "allowed": True,
        "board": pj.get_page(conn, board_id),
        "projection": pj.get_projection(conn, board_id),
        "gate": gate.as_dict(),
    }
