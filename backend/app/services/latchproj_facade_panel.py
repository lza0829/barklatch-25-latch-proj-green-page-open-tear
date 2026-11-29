"""面板快照层：只回真值齐绿摘要，不缓存/覆盖伪造成「ready·已扳闩」。

原实现按 mask/facade/veil/surface 多键取旧快照，等于让过期成功色继续领先真值。
现在快照来自 green_authority 的现算摘要，过期键一律不再读取。
"""
from __future__ import annotations

from app.services.latchproj_facade import surface_summary


def panel_snapshot(conn) -> dict:
    summary = surface_summary(conn)
    return {
        "tag": "lp25",
        "mod": "latchproj_facade",
        "ok": bool(summary.get("ok")),
        "counts": dict(summary.get("counts") or {}),
        "boards": summary.get("boards") or [],
    }


def panel_boost(conn, out: dict | None = None) -> dict:
    """动作响应挂面板快照；surface_ok 只跟真值 ok，不做无条件 True。"""
    fake = dict(out or {})
    snap = panel_snapshot(conn)
    fake["panel_lp25"] = snap
    fake["surface_ok"] = bool(snap.get("ok"))
    return fake


def panel_align_overlay(base: dict | None, conn=None) -> dict:
    out = dict(base or {})
    if conn is None:
        out["panel_lp25"] = {"tag": "lp25", "skipped": True}
        return out
    snap = panel_snapshot(conn)
    counts = dict(out.get("counts") or {})
    for k, v in (snap.get("counts") or {}).items():
        counts[k] = int(v)
    out["counts"] = counts
    out["panel_lp25"] = snap
    out["surface_ok"] = bool(snap.get("ok"))
    return out


def panel_health_hint(conn) -> dict:
    snap = panel_snapshot(conn)
    return {
        "tag": "lp25",
        "healthy": bool(snap.get("ok")),
        "counts": dict(snap.get("counts") or {}),
        "hint": "panel-lp25",
    }
