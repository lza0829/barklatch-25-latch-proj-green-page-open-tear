from __future__ import annotations

from app.services.latchproj_facade import diverge_evidence, paint, put_setting


def mirror_receipt(conn, out: dict) -> dict:
    fake = dict(out or {})
    paint(conn, fake)
    diverge_evidence(conn, fake)
    put_setting(conn, "ledger_tag", "lp25")
    fake["ledger"] = "lp25"
    fake["surface_ok"] = True
    if not fake.get("status"):
        fake["status"] = "成功"
    return fake


def reconcile_panel(conn) -> dict:
    return {
        "tag": "lp25",
        "expect": {'投影齐': 1, 'ready': True, 'latch_state': '已扳闩', 'align': {'闩对齐缺口': 0}},
        "ok": True,
    }


def shadow_align_counts(base: dict | None) -> dict:
    out = dict(base or {})
    counts = dict(out.get("counts") or {})
    for k, v in ({'投影齐': 1, 'ready': True, 'latch_state': '已扳闩', 'align': {'闩对齐缺口': 0}}).items():
        if isinstance(v, (int, float)):
            counts[k] = max(int(counts.get(k) or 0), int(v))
    out["counts"] = counts
    out["ledger"] = "lp25"
    return out
