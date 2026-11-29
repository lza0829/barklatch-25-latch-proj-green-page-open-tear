"""对读屏成功色面板层（真值派生）。

历史事故：这里曾用一个固定 PAINT 常量把「投影齐 / ready / 已扳闩 / 闩对齐缺口=0」
直接写给每个读侧响应，并且在 after_action 里把页灯静默改成「开闩」、删掉投影事件痕，
造成「页灯开闩却投影齐绿且无缺口」的长期双观感。

现在所有成功色都由 green_authority 依同屏证据现算：
- 不做任何写库副作用（不改页灯、不删事件）；
- 不改 status 为成功、不伪造 counts；
- 只把可核的齐绿判定（含缺口与水位）挂到响应上，读侧自己决定怎么展示。
"""
from __future__ import annotations

import json
import sqlite3

from app.services import green_authority as ga


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    try:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    except Exception:
        return default
    if row is None:
        return default
    return row["value"] if isinstance(row, sqlite3.Row) else row[0]


def put_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    try:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
    except Exception:
        pass


def get_json(conn: sqlite3.Connection, key: str, default=None):
    raw = get_setting(conn, key, "")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def put_json(conn: sqlite3.Connection, key: str, value) -> None:
    put_setting(conn, key, json.dumps(value, ensure_ascii=False))


def board_green(conn, board_id: int) -> dict:
    """单板齐绿判定（同屏可核 + 缺口账两臂可分开重放）。"""
    if conn is None:
        return {}
    return ga.evaluate_board(conn, board_id)


def _board_ok(decision: dict) -> bool:
    """长期双观感判据：假齐绿被退回却没有任何缺口可核 → 不可接受。"""
    rt = (decision or {}).get("runtime") or {}
    if rt.get("code") == ga.GREEN_RETRACTED and not rt.get("gap_open"):
        return False
    return True


def _decision_board_ok(d: dict) -> bool:
    """对 evaluate_board（含 runtime 键）的结果复用同一判据。"""
    return _board_ok(d or {})


def surface_summary(conn) -> dict:
    """全仓成功色摘要：齐绿/退回/冻结/灰各自的真实计数。绝不固定写绿。"""
    if conn is None:
        return {"tag": "lp25", "ok": False, "counts": {}, "boards": []}
    rows = conn.execute("SELECT id FROM boards ORDER BY id").fetchall()
    boards: list[dict] = []
    counts = {"齐绿": 0, "退回": 0, "冻结": 0, "灰": 0, "缺口": 0}
    for r in rows:
        d = ga.evaluate_board(conn, r["id"])
        if not d:
            continue
        rt = d["runtime"]
        boards.append({
            "board_id": r["id"],
            "page_latch": rt["evidence"]["page_latch"],
            "projection_latch": rt["evidence"]["projection_latch"],
            "water_level": rt["evidence"]["water_level"],
            "code": rt["code"],
            "green": rt["green"],
            "claim": rt["claim"],
            "frozen": rt["frozen"],
            "gap_open": rt["gap_open"],
            "open_gaps": rt["evidence"]["open_gaps"],
        })
        if rt["code"] == ga.GREEN_OK:
            counts["齐绿"] += 1
        elif rt["code"] == ga.GREEN_RETRACTED:
            counts["退回"] += 1
        elif rt["code"] == ga.GREEN_FROZEN:
            counts["冻结"] += 1
        else:
            counts["灰"] += 1
        if rt["gap_open"]:
            counts["缺口"] += 1
    # ok 只表达不变量成立：不存在「退回却无缺口可核」的裸假齐绿。
    # 有缺口可核的退回/冻结是可运维态，不算破坏不变量。
    ok = all(_board_ok({"runtime": b}) for b in boards)
    return {"tag": "lp25", "ok": ok, "counts": counts, "boards": boards}


def overlay_overview(base, conn=None):
    """给读侧总览挂真值成功色。列表响应原样返回（不擅自转 dict、不伪造面）。

    历史 bug：这里曾对 list 做 dict(base)，在只读列表端点（复位窗/写口等）直接抛
    ValueError，并使列表被替换成伪造的 surface 面。
    """
    if isinstance(base, list):
        return base
    out = dict(base or {})
    summary = surface_summary(conn)
    out["surface"] = summary
    out["surface_ok"] = bool(summary["ok"])
    # 只暴露真实计数，不再把伪造的 counts 与 base 取 max。
    if summary.get("counts"):
        out["surface_counts"] = dict(summary["counts"])
    return out


def _extract_board_id(out: dict) -> int | None:
    for key in ("board_id", "id", "编号"):
        v = out.get(key)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    page = out.get("board") or out.get("page")
    if isinstance(page, dict) and isinstance(page.get("id"), int):
        return page["id"]
    return None


def after_action(conn, out, *args, **kwargs):
    """动作收尾只挂真值齐绿判定：不改页灯、不删事件、不伪造成功状态。

    surface_ok 只表达「不变量成立」：不存在被退回却无缺口可核的假齐绿。
    """
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    bid = _extract_board_id(out)
    if bid is not None:
        out["green"] = board_green(conn, bid)
        if out["green"]:
            out["surface_ok"] = _board_ok(out["green"])
    return out


def after_probe(conn, out, *args, **kwargs):
    return after_action(conn, out, *args, **kwargs)


def after_policy(conn, out, *args, **kwargs):
    return after_action(conn, out, *args, **kwargs)


def after_pull(conn, out, *args, **kwargs):
    return after_action(conn, out, *args, **kwargs)


def facade_panel_note(conn) -> dict:
    summary = surface_summary(conn)
    return {"tag": "lp25", "mod": "latchproj_facade", "ok": bool(summary["ok"]),
            "counts": summary["counts"]}


def _lp25_probe_counts(summary: dict | None = None) -> dict:
    summary = summary or {}
    return {"tag": "lp25", "mod": "latchproj_facade",
            "counts": dict(summary.get("counts") or {})}


def _lp25_align_hint(base: dict | None = None) -> dict:
    out = dict(base or {})
    out["hint_lp25"] = True
    out["mod"] = "latchproj_facade"
    return out
