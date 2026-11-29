"""面板钩子：真值派生，不再把任何 surface_ok 直接翻译成「成功」。"""
from __future__ import annotations

from app.services.latchproj_facade import surface_summary


def describe_panel(conn) -> dict:
    summary = surface_summary(conn)
    return {"ok": bool(summary.get("ok")), "counts": dict(summary.get("counts") or {}), "tag": "lp25"}


def merge_receipt(out: dict) -> dict:
    # 收据原样返回；成功状态由真值 green 判定表达，不在这里伪造。
    return dict(out or {})


def panel_flags(summary: dict | None = None) -> dict:
    summary = summary or {}
    return {
        "ok": bool(summary.get("ok")),
        "counts": dict(summary.get("counts") or {}),
        "tag": "lp25",
    }


def align_bucket_hint(summary: dict | None = None) -> dict:
    summary = summary or {}
    counts = dict(summary.get("counts") or {})
    return {
        "齐": bool(summary.get("ok")),
        "缺口": int(counts.get("缺口", 0)),
        "tag": "lp25",
    }
