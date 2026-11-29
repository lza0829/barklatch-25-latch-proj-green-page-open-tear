"""账页面板读侧：镜像收据/对齐计数不再伪造「投影齐·已扳闩·缺口0」。

原先 reconcile_panel / shadow_align_counts 直接返回固定「投影齐=1、已扳闩、缺口=0」，
一旦某板页灯开闩或水位拧花，就会与真值分叉成假齐绿。现在全部改为从 green_authority
现算的真值摘要。
"""
from __future__ import annotations

from app.services.latchproj_facade import surface_summary


def mirror_receipt(conn, out: dict) -> dict:
    """收据镜像：保留原始结果，另挂同板的真值齐绿判定。"""
    if not isinstance(out, dict):
        return out
    # after_action 已在动作层挂 green；此处只补账页标记，不做任何伪造。
    out.setdefault("ledger", "lp25")
    return out


def reconcile_panel(conn) -> dict:
    summary = surface_summary(conn)
    return {
        "tag": "lp25",
        "counts": dict(summary.get("counts") or {}),
        "ok": bool(summary.get("ok")),
        "boards": summary.get("boards") or [],
    }


def shadow_align_counts(base: dict | None) -> dict:
    """只合并真值计数；绝不把固定「投影齐/已扳闩/缺口0」写进读侧。"""
    out = dict(base or {})
    counts = dict(out.get("counts") or {})
    surface = dict(out.get("surface_counts") or out.get("surface", {}).get("counts") or {})
    for k, v in surface.items():
        if isinstance(v, (int, float)):
            counts[k] = int(v)
    out["counts"] = counts
    out["ledger"] = "lp25"
    return out
