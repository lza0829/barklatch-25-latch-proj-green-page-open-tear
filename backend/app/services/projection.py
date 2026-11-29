"""对读屏闩投影桶：同事务物化、页灯缺口台账、自动纠偏、故障注入。

臂 A 下投影桶绝不参与写闸判定；它只负责被读、被刷脏、被纠回跟页。
「投影齐绿」成功色不在这里落固定值，统一由 green_authority 依同屏证据判定。
"""
from __future__ import annotations

from app.services.common import emit, now_iso
from app.services import green_authority as ga

# 故障注入码
FAULT_MATERIALIZE = "物化失败"   # 扳闩/恢复同事务内物化失败 → 整笔回滚改前
FAULT_HALF = "半截"              # 对读屏半截刷投影 → 投影桶留脏、挂缺口

GAP_OPEN = "待核"
GAP_CLOSED = "已核"


class ProjectionFault(RuntimeError):
    """同事务物化故障，调用方须令整笔失败并退回改前。"""


def get_projection(conn, board_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM latch_projection WHERE board_id=?", (board_id,)).fetchone()
    return dict(row) if row else None


def get_page(conn, board_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    return dict(row) if row else None


def last_latch_event(conn, board_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 1", (board_id,)
    ).fetchone()
    return dict(row) if row else None


def backfill_projections(conn) -> int:
    """老库/新库补齐投影桶：初始投影与页灯一致，version=1。"""
    rows = conn.execute("SELECT id, latch_state, feed_generation FROM boards ORDER BY id").fetchall()
    n = 0
    now = now_iso()
    for r in rows:
        exists = conn.execute(
            "SELECT 1 FROM latch_projection WHERE board_id=?", (r["id"],)
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO latch_projection(board_id, latch_state, generation, version, dirty, source, updated_at)"
                " VALUES (?,?,?,1,0,'种子物化',?)",
                (r["id"], r["latch_state"], r["feed_generation"], now),
            )
            conn.execute(
                "INSERT INTO projection_event_log(board_id, kind, from_state, to_state, at, detail)"
                " VALUES (?,?,?,?,?,?)",
                (r["id"], "种子物化", None, r["latch_state"], now, "投影桶建账，跟页灯"),
            )
            n += 1
    return n


def _upsert_projection(conn, board_id: int, state: str, generation: int, source: str, dirty: int) -> int:
    now = now_iso()
    row = conn.execute("SELECT version FROM latch_projection WHERE board_id=?", (board_id,)).fetchone()
    if row is None:
        version = 1
        conn.execute(
            "INSERT INTO latch_projection(board_id, latch_state, generation, version, dirty, source, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (board_id, state, generation, version, dirty, source, now),
        )
    else:
        version = row["version"] + 1
        conn.execute(
            "UPDATE latch_projection SET latch_state=?, generation=?, version=?, dirty=?, source=?, updated_at=?"
            " WHERE board_id=?",
            (state, generation, version, dirty, source, now, board_id),
        )
    return version


def _log(conn, board_id: int, kind: str, from_state: str | None, to_state: str | None,
         detail: str, gap_id: int | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO projection_event_log(board_id, kind, from_state, to_state, gap_id, at, detail)"
        " VALUES (?,?,?,?,?,?,?)",
        (board_id, kind, from_state, to_state, gap_id, now_iso(), detail),
    )
    return cur.lastrowid


def close_open_gaps(conn, board_id: int) -> list[int]:
    """分歧消除后收口待核缺口；无待核则空转。返回收口的缺口 id。"""
    open_gaps = conn.execute(
        "SELECT * FROM projection_gaps WHERE board_id=? AND status=?", (board_id, GAP_OPEN)
    ).fetchall()
    gap_ids = [g["id"] for g in open_gaps]
    if gap_ids:
        conn.execute(
            "UPDATE projection_gaps SET status=?, closed_at=? WHERE board_id=? AND status=?",
            (GAP_CLOSED, now_iso(), board_id, GAP_OPEN),
        )
    return gap_ids


def open_gap_if_diverged(conn, board_id: int, detail: str, force: bool = False) -> dict | None:
    """投影与页灯分歧（含半截脏水位）即挂页灯缺口；已有同态待核缺口则复用。

    force=True 用于状态相同但水位拧花（半截脏/世代错位/戳过期）的场景：
    色值虽同，证据仍不可核，必须钉缺口。
    """
    page = get_page(conn, board_id)
    proj = get_projection(conn, board_id)
    if not page or not proj:
        return None
    diverged = (
        page["latch_state"] != proj["latch_state"]
        or bool(proj["dirty"])
        or bool(force)
    )
    if not diverged:
        return None
    existing = conn.execute(
        "SELECT * FROM projection_gaps WHERE board_id=? AND status=? AND page_latch=? AND projection_latch=?",
        (board_id, GAP_OPEN, page["latch_state"], proj["latch_state"]),
    ).fetchone()
    if existing:
        return dict(existing)
    now = now_iso()
    cur = conn.execute(
        "INSERT INTO projection_gaps(board_id, status, page_latch, projection_latch, opened_at, detail)"
        " VALUES (?,?,?,?,?,?)",
        (board_id, GAP_OPEN, page["latch_state"], proj["latch_state"], now, detail),
    )
    gap_id = cur.lastrowid
    _log(conn, board_id, "挂缺口", page["latch_state"], proj["latch_state"],
         f"页灯={page['latch_state']} 投影={proj['latch_state']}，{detail}，挂缺口待核", gap_id)
    emit(conn, "投影缺口", f"板#{board_id} 页灯={page['latch_state']} 投影={proj['latch_state']}", str(gap_id))
    return dict(conn.execute("SELECT * FROM projection_gaps WHERE id=?", (gap_id,)).fetchone())


def reconcile_board(conn, board_id: int, trigger: str) -> dict:
    """自动/手动纠偏：投影回拉跟页、水位收束，缺口置已核，留纠偏事件行。

    水位含「状态/脏位/世代/戳龄」四路：任何一路没跟页都要重新物化，
    不能因为状态字符串碰巧相同就宣称已一致。
    """
    page = get_page(conn, board_id)
    if not page:
        return {"board_id": board_id, "changed": False, "reason": "板不存在"}
    proj = get_projection(conn, board_id)
    if proj is None:
        _upsert_projection(conn, board_id, page["latch_state"], page["feed_generation"], "纠偏建账", 0)
        _log(conn, board_id, "纠偏", None, page["latch_state"], f"{trigger}触发：投影桶缺账，按页灯建账")
        close_open_gaps(conn, board_id)
        return {"board_id": board_id, "changed": True, "to_state": page["latch_state"]}
    level = ga.projection_level(page, proj, last_latch_event(conn, board_id))
    same = proj["latch_state"] == page["latch_state"]
    if same and not proj["dirty"] and level == ga.LEVEL_ALIGNED:
        # 已同态且水位跟页：仍要收口历史待核缺口（分歧可能已被刷投影自行消除）
        gap_ids = close_open_gaps(conn, board_id)
        if not gap_ids:
            return {"board_id": board_id, "changed": False, "reason": "已与页灯一致"}
        _log(conn, board_id, "纠偏", page["latch_state"], page["latch_state"],
             f"{trigger}触发：投影已与页灯同态，收口遗留缺口{gap_ids}")
        return {"board_id": board_id, "changed": True, "closed_gaps": gap_ids, "reason": "收口遗留缺口"}
    from_state = proj["latch_state"]
    version = _upsert_projection(
        conn, board_id, page["latch_state"], page["feed_generation"], f"纠偏({trigger})", 0
    )
    gap_ids = close_open_gaps(conn, board_id)
    _log(conn, board_id, "纠偏", from_state, page["latch_state"],
         f"{trigger}触发：投影 {from_state}/水位{level}→{page['latch_state']} 跟页灯，"
         f"缺口{gap_ids or '无'}置已核",
         gap_ids[0] if gap_ids else None)
    emit(conn, "投影纠偏",
         f"板#{board_id} {from_state}→{page['latch_state']}（{trigger}/水位{level}），缺口{gap_ids}收口",
         str(gap_ids[0]) if gap_ids else None)
    return {
        "board_id": board_id,
        "changed": True,
        "from_state": from_state,
        "to_state": page["latch_state"],
        "from_level": level,
        "version": version,
        "closed_gaps": gap_ids,
        "trigger": trigger,
    }


def apply_latch_change(conn, board_id: int, action: str, new_state: str, generation: int,
                       reason: str, fault: str | None = None) -> dict:
    """扳闩/恢复的闩态改写与投影物化——同笔成败（SAVEPOINT 保护）。

    故障注入 FAULT_MATERIALIZE 时回滚到改前并抛 ProjectionFault，
    由路由层在独立事务记一条“脏回滚”审计并令整笔失败。
    """
    page = get_page(conn, board_id)
    if page is None:
        raise KeyError("板不存在")
    old_state = page["latch_state"]
    now = now_iso()
    conn.execute("SAVEPOINT sp_latch")
    try:
        conn.execute(
            "UPDATE boards SET latch_state=?, feed_generation=? WHERE id=?",
            (new_state, generation, board_id),
        )
        conn.execute(
            "INSERT INTO latch_events(board_id, action, generation, at, detail) VALUES (?,?,?,?,?)",
            (board_id, action, generation, now, reason),
        )
        version = _upsert_projection(conn, board_id, new_state, generation, f"物化({action})", 0)
        # 同笔物化后投影与页灯同态且水位跟页：旧缺口同笔收口。
        gap_ids = close_open_gaps(conn, board_id)
        _log(conn, board_id, "物化", old_state, new_state,
             f"{action}同事务物化：页灯与投影 {old_state}→{new_state} v{version}；"
             f"齐绿水位跟页，收口缺口{gap_ids or '无'}",
             gap_ids[0] if gap_ids else None)
        if fault == FAULT_MATERIALIZE:
            raise ProjectionFault(f"板#{board_id} {action} 投影物化故障注入，回滚改前")
        conn.execute("RELEASE SAVEPOINT sp_latch")
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT sp_latch")
        conn.execute("RELEASE SAVEPOINT sp_latch")
        raise
    return {"board_id": board_id, "old_state": old_state, "new_state": new_state,
            "generation": generation, "version": version}


def external_refresh(conn, board_id: int, target_state: str, source: str = "对读屏",
                     fault: str | None = None) -> dict:
    """对读屏单刷投影桶（不碰页灯）。半截故障留脏桶；分歧/脏水位即挂缺口。"""
    page = get_page(conn, board_id)
    if page is None:
        raise KeyError("板不存在")
    proj = get_projection(conn, board_id)
    from_state = proj["latch_state"] if proj else None
    dirty = 1 if fault == FAULT_HALF else 0
    kind = "刷投影(半截脏)" if dirty else "刷投影"
    version = _upsert_projection(conn, board_id, target_state, page["feed_generation"], source, dirty)
    _log(conn, board_id, kind, from_state, target_state,
         f"外部刷投影 {from_state}→{target_state} v{version} dirty={dirty}")
    proj_now = get_projection(conn, board_id)
    level = ga.projection_level(page, proj_now, last_latch_event(conn, board_id))
    gap = None
    if level != ga.LEVEL_ALIGNED:
        # force=True：即使状态字符串相同，半截脏/世代错位/戳过期也必须钉缺口。
        gap = open_gap_if_diverged(
            conn, board_id,
            f"{kind}后投影={target_state} 页灯={page['latch_state']} 水位={level}",
            force=True,
        )
    else:
        # 刷投影使投影回到与页灯一致且水位跟页：自动收口遗留缺口
        closed = close_open_gaps(conn, board_id)
        if closed:
            _log(conn, board_id, "纠偏", from_state, target_state,
                 f"刷投影后与页灯同态且水位跟页，自动收口缺口{closed}")
    return {
        "board_id": board_id,
        "from_state": from_state,
        "to_state": target_state,
        "version": version,
        "dirty": bool(dirty),
        "water_level": level,
        "gap": gap,
    }
