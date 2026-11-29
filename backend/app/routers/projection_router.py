from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db, db_immediate
from app.services.common import rows_to_list
from app.services import latch_authority as auth
from app.services import green_authority as ga
from app.services import projection as pj

router = APIRouter(tags=["对读投影桶"])


class RefreshIn(BaseModel):
    board_id: int
    latch_state: str  # 对读屏把投影刷成的目标态
    source: str = "对读屏"
    fault: str | None = None  # 半截：投影桶留脏


class BoardIn(BaseModel):
    board_id: int


@router.get("/投影桶")
def list_projections():
    with db() as conn:
        return rows_to_list(conn.execute(
            "SELECT p.*, b.latch_state AS page_latch_state "
            "FROM latch_projection p JOIN boards b ON b.id=p.board_id ORDER BY p.board_id"
        ).fetchall())


@router.get("/投影桶/{board_id}")
def projection_detail(board_id: int):
    """排障探针：投影桶详情 + 页灯对照 + 待核缺口。"""
    with db() as conn:
        page = pj.get_page(conn, board_id)
        if not page:
            raise HTTPException(404, "板不存在")
        proj = pj.get_projection(conn, board_id)
        gaps = rows_to_list(conn.execute(
            "SELECT * FROM projection_gaps WHERE board_id=? ORDER BY id DESC", (board_id,)
        ).fetchall())
        logs = rows_to_list(conn.execute(
            "SELECT * FROM projection_event_log WHERE board_id=? ORDER BY id DESC LIMIT 20", (board_id,)
        ).fetchall())
        return {"page": page, "projection": proj, "gaps": gaps, "event_log": logs,
                "green": ga.evaluate_board(conn, board_id)}


@router.post("/投影桶/刷投影")
def refresh_projection(body: RefreshIn):
    """对读屏单刷投影桶（不碰页灯）。半截故障留脏；分歧挂页灯缺口。"""
    if body.latch_state not in (auth.OPEN, auth.TRIPPED):
        raise HTTPException(422, "latch_state 仅允许 开闩 / 已扳闩")
    with db_immediate() as conn:
        try:
            out = pj.external_refresh(
                conn, body.board_id, body.latch_state, source=body.source, fault=body.fault
            )
        except KeyError:
            raise HTTPException(404, "板不存在")
        return {
            "projection": pj.get_projection(conn, body.board_id),
            "page": pj.get_page(conn, body.board_id),
            "green": ga.evaluate_board(conn, body.board_id),
            **out,
        }


@router.post("/投影桶/纠偏")
def reconcile(body: BoardIn):
    """手动触发投影纠偏：投影回拉跟页，缺口收口。"""
    with db_immediate() as conn:
        if not pj.get_page(conn, body.board_id):
            raise HTTPException(404, "板不存在")
        out = pj.reconcile_board(conn, body.board_id, "手动")
        return {"result": out, "projection": pj.get_projection(conn, body.board_id),
                "green": ga.evaluate_board(conn, body.board_id)}


@router.get("/投影缺口")
def list_gaps(board_id: int | None = None, status: str | None = None):
    with db() as conn:
        sql = "SELECT g.*, b.latch_state AS page_now, p.latch_state AS projection_now " \
              "FROM projection_gaps g JOIN boards b ON b.id=g.board_id " \
              "LEFT JOIN latch_projection p ON p.board_id=g.board_id WHERE 1=1"
        args: list = []
        if board_id is not None:
            sql += " AND g.board_id=?"
            args.append(board_id)
        if status is not None:
            sql += " AND g.status=?"
            args.append(status)
        sql += " ORDER BY g.id DESC LIMIT 120"
        return rows_to_list(conn.execute(sql, args).fetchall())


@router.get("/投影事件")
def list_projection_events(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute(
                "SELECT * FROM projection_event_log ORDER BY id DESC LIMIT 120"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM projection_event_log WHERE board_id=? ORDER BY id DESC LIMIT 120",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


@router.get("/对读/判定/{board_id}")
def decide(board_id: int):
    """读侧「此刻算不算已扳」：臂A/臂B按各自选定臂可重放，结论分开给出。"""
    with db() as conn:
        page = pj.get_page(conn, board_id)
        if not page:
            raise HTTPException(404, "板不存在")
        last_action_row = conn.execute(
            "SELECT * FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 1", (board_id,)
        ).fetchone()
        last_action = dict(last_action_row) if last_action_row else None
        proj = pj.get_projection(conn, board_id)
        proj_tail = rows_to_list(conn.execute(
            "SELECT * FROM projection_event_log WHERE board_id=? ORDER BY id DESC LIMIT 5", (board_id,)
        ).fetchall())
        arm_a = auth.decide_trip_arm_a(page["latch_state"], page["feed_generation"], last_action)
        arm_b = auth.decide_trip_arm_b(
            proj["latch_state"] if proj else None,
            proj["version"] if proj else None,
            proj["updated_at"] if proj else None,
            proj_tail,
        )
        win = conn.execute(
            "SELECT * FROM reset_windows WHERE board_id=? AND status='开窗' ORDER BY id DESC LIMIT 1",
            (board_id,),
        ).fetchone()
        window_forbid = bool(win and win["forbid_write"])
        runtime = auth.write_gate(page["latch_state"], page["feed_generation"], last_action, window_forbid)
        open_gaps = rows_to_list(conn.execute(
            "SELECT * FROM projection_gaps WHERE board_id=? AND status='待核' ORDER BY id", (board_id,)
        ).fetchall())
        green = ga.evaluate_board(conn, board_id)
        return {
            "runtime_arm": auth.RUNTIME_ARM,
            "runtime_arm_name": auth.ARM_NAME[auth.RUNTIME_ARM],
            "page": page,
            "projection": proj,
            "open_gaps": open_gaps,
            "window_forbid": window_forbid,
            "arm_a": arm_a.as_dict(),
            "arm_b": arm_b.as_dict(),
            "runtime_gate": runtime.as_dict(),
            "diverged": bool(proj and proj["latch_state"] != page["latch_state"]),
            # 齐绿成功色判定（另一问题域：投影齐绿是否算已扳成功）
            "green_runtime_arm": ga.RUNTIME_GREEN_ARM,
            "green_runtime_arm_name": ga.GREEN_ARM_NAME[ga.RUNTIME_GREEN_ARM],
            "green": green,
        }


@router.get("/对读/齐绿/{board_id}")
def green_verdict(board_id: int):
    """排障探针：投影齐绿是否算已扳成功（同屏可核臂 vs 缺口账臂，分开重放）。"""
    with db() as conn:
        if not pj.get_page(conn, board_id):
            raise HTTPException(404, "板不存在")
        return ga.evaluate_board(conn, board_id)
