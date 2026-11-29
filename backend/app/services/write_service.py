"""业务写口核心事务（臂 A）。路由与抢锁脚本共用，保证同一套闸口语义。

不抛业务异常：返回带 allowed/code 的决策结果，由调用方翻译成 HTTP 状态，
确保拒写留痕与写前纠偏在同一事务里正常提交（不会因 409 回滚）。
"""
from __future__ import annotations

from app.services.common import emit, now_iso
from app.services import latch_authority as auth
from app.services import green_authority as ga
from app.services import projection as pj


class GateError(Exception):
    """供需要异常语义的内部调用使用（如扳闩幂等校验）。"""

    def __init__(self, code: str, detail: str, basis: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.basis = basis


def attempt_write(conn, board_id: int, payload: str, reconcile_first: bool = True) -> dict:
    b = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    if not b:
        raise KeyError("板不存在")
    reconcile = pj.reconcile_board(conn, board_id, "写口") if reconcile_first else None
    win = conn.execute(
        "SELECT * FROM reset_windows WHERE board_id=? AND status='开窗' ORDER BY id DESC LIMIT 1",
        (board_id,),
    ).fetchone()
    window_forbid = bool(win and win["forbid_write"])
    last_action_row = conn.execute(
        "SELECT * FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 1", (board_id,)
    ).fetchone()
    last_action = dict(last_action_row) if last_action_row else None
    # 固定臂 A：已扳判定只听页灯，投影桶状态不参与
    gate = auth.write_gate(b["latch_state"], b["feed_generation"], last_action, window_forbid)
    now = now_iso()
    allowed = gate.code == auth.WRITE_ALLOWED

    def record(result: str, note: str) -> int:
        cur = conn.execute(
            "INSERT INTO write_attempts(board_id, payload, result, at, note, code)"
            " VALUES (?,?,?,?,?,?)",
            (board_id, payload, result, now, note, gate.code),
        )
        return cur.lastrowid

    if gate.code == auth.RESET_WINDOW_FORBID:
        wid = record("拒写", "复位窗内禁业务写")
        emit(conn, "拒写", f"板#{board_id} {gate.code} 复位窗禁写", str(wid))
    elif gate.code == auth.PAGE_LATCH_TRIPPED:
        wid = record("拒写", "页灯已扳闩（臂A），投影状态不参与判定")
        emit(conn, "拒写", f"板#{board_id} {gate.code} 页灯已扳拒写 | {gate.basis}", str(wid))
    else:
        wid = record("写成", "页灯开闩放行（臂A）")
        emit(conn, "业务写", f"板#{board_id} 写成 {gate.code} | {gate.basis}", str(wid))
    # 写口拒写条：齐绿判定必须跟可核一侧或跟缺口，不得与页灯各说各话。
    green = ga.evaluate_board(conn, board_id)
    return {
        "allowed": allowed,
        "attempt": dict(conn.execute("SELECT * FROM write_attempts WHERE id=?", (wid,)).fetchone()),
        "gate": gate.as_dict(),
        "green": green,
        "reconcile": reconcile,
    }
