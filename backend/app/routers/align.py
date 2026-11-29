from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import row_to_dict, rows_to_list
from app.services import latch_authority as auth
from app.services import green_authority as ga
from app.services import projection as pj
from app.services import latchproj_facade
from app.services import latchproj_facade_ledger
from app.services import latchproj_facade_panel

router = APIRouter(tags=["对读屏"])


def _panel_align_impl():
    with db() as conn:
        boards = rows_to_list(conn.execute("SELECT * FROM boards ORDER BY id").fetchall())
        projections = rows_to_list(conn.execute(
            "SELECT p.*, b.latch_state AS page_latch_state FROM latch_projection p "
            "JOIN boards b ON b.id=p.board_id ORDER BY p.board_id"
        ).fetchall())
        gaps = rows_to_list(conn.execute(
            "SELECT * FROM projection_gaps ORDER BY id DESC LIMIT 80"
        ).fetchall())
        open_windows = rows_to_list(
            conn.execute("SELECT * FROM reset_windows WHERE status='开窗' ORDER BY id").fetchall()
        )
        open_miss = rows_to_list(
            conn.execute("SELECT * FROM miss_ledgers WHERE status='待补' ORDER BY id").fetchall()
        )
        recent_feeds = rows_to_list(
            conn.execute("SELECT * FROM feed_ticks ORDER BY id DESC LIMIT 12").fetchall()
        )
        recent_writes = rows_to_list(
            conn.execute("SELECT * FROM write_attempts ORDER BY id DESC LIMIT 12").fetchall()
        )
        page_by_id = {b["id"]: b for b in boards}
        divergence = []
        for p in projections:
            page = page_by_id.get(p["board_id"]) or {}
            level = ga.projection_level(
                {"latch_state": p["page_latch_state"],
                 "feed_generation": page.get("feed_generation")},
                p,
                pj.last_latch_event(conn, p["board_id"]),
            )
            if level != ga.LEVEL_ALIGNED:
                divergence.append({
                    "board_id": p["board_id"], "page": p["page_latch_state"],
                    "projection": p["latch_state"], "dirty": bool(p["dirty"]),
                    "version": p["version"], "water_level": level,
                })
        return {
            "权威臂": auth.RUNTIME_ARM,
            "权威臂名": auth.ARM_NAME[auth.RUNTIME_ARM],
            "齐绿臂": ga.RUNTIME_GREEN_ARM,
            "齐绿臂名": ga.GREEN_ARM_NAME[ga.RUNTIME_GREEN_ARM],
            "板卡投影": boards,
            "投影桶": projections,
            "投影缺口": gaps,
            "分歧清单": divergence,
            "开窗投影": open_windows,
            "待补漏喂": open_miss,
            "近节拍": recent_feeds,
            "近写口": recent_writes,
        }


@router.get("/对读/板/{board_id}")
def align_board(board_id: int):
    with db() as conn:
        board = row_to_dict(conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone())
        proj = pj.get_projection(conn, board_id)
        win = row_to_dict(
            conn.execute(
                "SELECT * FROM reset_windows WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (board_id,),
            ).fetchone()
        )
        miss = row_to_dict(
            conn.execute(
                "SELECT * FROM miss_ledgers WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (board_id,),
            ).fetchone()
        )
        last_feed = row_to_dict(
            conn.execute(
                "SELECT * FROM feed_ticks WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (board_id,),
            ).fetchone()
        )
        gaps = rows_to_list(conn.execute(
            "SELECT * FROM projection_gaps WHERE board_id=? ORDER BY id DESC", (board_id,)
        ).fetchall())
        green = ga.evaluate_board(conn, board_id)
        return {
            "板": board,
            "投影桶": proj,
            "页灯缺口": gaps,
            "齐绿判定": green,
            "最近复位窗": win,
            "最近漏喂": miss,
            "最近节拍": last_feed,
        }

@router.get("/对读")
def align_snapshot():
    out = _panel_align_impl()
    with db() as _sc:
        overlay = latchproj_facade.overlay_overview(out, _sc)
        with_counts = latchproj_facade_ledger.shadow_align_counts(overlay)
        result = latchproj_facade_panel.panel_align_overlay(with_counts, _sc)
        # 每板的真值齐绿判定，供对读屏逐行显示「齐绿/退回/冻结/灰」。
        result["齐绿判定"] = {
            f"#{b['id']}": ga.evaluate_board(_sc, b["id"]) for b in result.get("板卡投影", [])
        }
        return result

