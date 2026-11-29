from __future__ import annotations
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from app.db import db, db_immediate
from app.services.common import now_iso, rows_to_list, emit
from app.services import latch_authority as auth
from app.services import green_authority as ga
from app.services import projection as pj
from app.services import latch_service, write_service
from app.services import latchproj_facade

router = APIRouter(tags=["复位闩"])


class TripIn(BaseModel):
    board_id: int
    reason: str = "超时未喂"
    fault: str | None = None  # 故障注入：物化失败


class ManualLatchIn(BaseModel):
    board_id: int
    latch_state: str  # 开闩 / 已扳闩：手改页灯，模拟现场直接拨闩
    reason: str = "现场手改闩"


@router.get("/闩事件")
def list_latch_events(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute("SELECT * FROM latch_events ORDER BY id DESC LIMIT 80").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 80",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


def _panel_trip_impl(body: TripIn):
    dirty = False
    with db_immediate() as conn:
        try:
            out = latch_service.trip_latch_tx(conn, body.board_id, body.reason, fault=body.fault)
        except KeyError:
            raise HTTPException(404, "板不存在")
        except write_service.GateError as e:
            raise HTTPException(409, f"{e.code}: {e.detail}")
        except pj.ProjectionFault:
            dirty = True  # 事务即将退出并回滚；审计须在锁释放后的独立事务写
            out = None
    if dirty:
        _audit_dirty_rollback(body.board_id, "扳闩")
        raise HTTPException(500, "投影物化失败，扳闩整笔回滚（页灯/投影停在改前）")
    return out


def _panel_recover_impl(body: TripIn):
    dirty = False
    with db_immediate() as conn:
        try:
            out = latch_service.recover_latch_tx(conn, body.board_id, body.reason, fault=body.fault)
        except KeyError:
            raise HTTPException(404, "板不存在")
        except pj.ProjectionFault:
            dirty = True
            out = None
    if dirty:
        _audit_dirty_rollback(body.board_id, "恢复")
        raise HTTPException(500, "投影物化失败，恢复整笔回滚（页灯/投影停在改前）")
    if not out["allowed"]:
        return JSONResponse(status_code=409, content=out)
    return out


def _audit_dirty_rollback(board_id: int, action: str) -> None:
    """业务事务已回滚，独立事务留一条脏回滚审计（不随业务笔回滚）。"""
    with db() as audit_conn:
        emit(audit_conn, "脏回滚",
             f"板#{board_id} {action}投影物化失败，整笔退回改前（页灯/投影停在改前态）")


@router.post("/闩/手改页灯")
def manual_latch(body: ManualLatchIn):
    """现场直接拨板卡册闩态灯（页灯事实源），不物化投影——分歧自动挂缺口。"""
    if body.latch_state not in (auth.OPEN, auth.TRIPPED):
        raise HTTPException(422, "latch_state 仅允许 开闩 / 已扳闩")
    with db_immediate() as conn:
        b = conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
        if not b:
            raise HTTPException(404, "板不存在")
        old = b["latch_state"]
        conn.execute(
            "UPDATE boards SET latch_state=? WHERE id=?", (body.latch_state, body.board_id)
        )
        conn.execute(
            "INSERT INTO latch_events(board_id, action, generation, at, detail) VALUES (?,?,?,?,?)",
            (body.board_id, "手改页灯", b["feed_generation"], now_iso(),
             f"{old}→{body.latch_state}：{body.reason}（不物化投影）"),
        )
        gap = pj.open_gap_if_diverged(
            conn, body.board_id, f"手改页灯 {old}→{body.latch_state}，投影未物化"
        )
        return {
            "board": pj.get_page(conn, body.board_id),
            "projection": pj.get_projection(conn, body.board_id),
            "gap": gap,
            "green": ga.evaluate_board(conn, body.board_id),
        }

@router.post("/闩/扳闩")
def trip_latch(body: TripIn):
    out = _panel_trip_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return latchproj_facade.after_action(_sc, out)

@router.post("/闩/恢复")
def recover_latch(body: TripIn):
    out = _panel_recover_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return latchproj_facade.after_action(_sc, out)

