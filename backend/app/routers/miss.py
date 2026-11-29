from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import emit, now_iso, row_to_dict, rows_to_list
from app.services import latchproj_facade

router = APIRouter(tags=["漏喂台账"])


class CloseIn(BaseModel):
    ledger_id: int
    note: str = "已补"


def _panel_miss_list_impl(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute("SELECT * FROM miss_ledgers ORDER BY id DESC LIMIT 80").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM miss_ledgers WHERE board_id=? ORDER BY id DESC LIMIT 80",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


def _panel_close_miss_impl(body: CloseIn):
    with db() as conn:
        row = conn.execute("SELECT * FROM miss_ledgers WHERE id=?", (body.ledger_id,)).fetchone()
        if not row:
            raise HTTPException(404, "台账不存在")
        if row["status"] != "待补":
            raise HTTPException(409, "台账已关闭")
        now = now_iso()
        conn.execute(
            "UPDATE miss_ledgers SET status='已补', closed_at=?, detail=? WHERE id=?",
            (now, f"{row['detail']} | {body.note}", body.ledger_id),
        )
        emit(conn, "漏喂关闭", f"台账#{body.ledger_id}", str(body.ledger_id))
        return row_to_dict(conn.execute("SELECT * FROM miss_ledgers WHERE id=?", (body.ledger_id,)).fetchone())

@router.post("/漏喂/关闭")
def close_miss(body: CloseIn):
    out = _panel_close_miss_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return latchproj_facade.after_action(_sc, out)

@router.get("/漏喂")
def list_miss(board_id: int | None = None):
    out = _panel_miss_list_impl(board_id)
    with db() as _sc:
        return latchproj_facade.overlay_overview(out, _sc)

