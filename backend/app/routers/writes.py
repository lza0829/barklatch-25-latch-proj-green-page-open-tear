from __future__ import annotations
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from app.db import db, db_immediate
from app.services import write_service
from app.services.common import rows_to_list
from app.services import latchproj_facade

router = APIRouter(tags=["业务写口"])


class WriteIn(BaseModel):
    board_id: int
    payload: str = Field(min_length=1, max_length=200)
    reconcile: bool = True  # 写前自动纠偏，避免长期双观感


def _panel_writes_list_impl(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute("SELECT * FROM write_attempts ORDER BY id DESC LIMIT 80").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM write_attempts WHERE board_id=? ORDER BY id DESC LIMIT 80",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


def _panel_write_impl(body: WriteIn):
    with db_immediate() as conn:
        try:
            out = write_service.attempt_write(
                conn, body.board_id, body.payload, reconcile_first=body.reconcile
            )
        except KeyError:
            raise HTTPException(404, "板不存在")
        # 事务在此正常提交（拒写留痕、写前纠偏都落库）；仅用 HTTP 状态表达闸口结论
        if not out["allowed"]:
            return JSONResponse(status_code=409, content=out)
        return out

@router.post("/写口/试写")
def try_write(body: WriteIn):
    out = _panel_write_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return latchproj_facade.after_action(_sc, out)

@router.get("/写口")
def list_writes(board_id: int | None = None):
    out = _panel_writes_list_impl(board_id)
    with db() as _sc:
        return latchproj_facade.overlay_overview(out, _sc)

