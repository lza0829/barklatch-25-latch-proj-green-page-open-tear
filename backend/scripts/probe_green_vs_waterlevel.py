#!/usr/bin/env python
"""对敲脚本：页灯探针 × 投影水位 × 齐绿重放，逐板核对不许各说各话。

对每块板做三路只读取样（同一写锁连接内）：
  1) 页灯探针（boards.latch_state / feed_generation）
  2) 投影水位（green_authority.projection_level：状态/脏位/世代/戳龄）
  3) 齐绿两臂重放（green_authority.evaluate）
断言：
  - 页灯开闩而投影齐绿（假齐绿）时，臂A必退回、臂B必冻结，且必须挂待核缺口；
  - 水位与齐绿证据逐字段一致（探针 × 水位对敲不打架）；
  - 全仓不存在「页灯开闩却投影齐绿且无缺口」的长期双观感。
构造 favicon 场景后再取样，输出 JSON 摘要。独立临时库，不影响应用数据。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("BARKLATCH_DB", str(Path(tempfile.mkdtemp(prefix="green-probe-")) / "probe.db"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_common import reset_db, run_with_lock  # noqa: E402
from app.services import projection as pj, green_authority as ga  # noqa: E402
from app.services.latch_authority import OPEN, TRIPPED  # noqa: E402

BOARD = 1


def _setup_fake_green(conn):
    """制造假齐绿：页灯开闩，对读屏把投影刷成已扳（挂缺口）。"""
    return pj.external_refresh(conn, BOARD, TRIPPED, source="对敲刷投影")


def _probe(conn) -> dict:
    page = pj.get_page(conn, BOARD)
    proj = pj.get_projection(conn, BOARD)
    level = ga.projection_level(page, proj, pj.last_latch_event(conn, BOARD))
    gaps = [dict(r) for r in conn.execute(
        "SELECT * FROM projection_gaps WHERE board_id=? AND status='待核' ORDER BY id", (BOARD,)
    ).fetchall()]
    green = ga.evaluate_board(conn, BOARD)
    return {
        "page": {"latch_state": page["latch_state"], "generation": page["feed_generation"]},
        "projection": {"latch_state": proj["latch_state"], "dirty": bool(proj["dirty"]),
                       "generation": proj["generation"], "version": proj["version"],
                       "updated_at": proj["updated_at"]},
        "water_level": level,
        "open_gaps": [g["id"] for g in gaps],
        "green": green,
    }


def main() -> dict:
    reset_db(os.environ["BARKLATCH_DB"])
    run_with_lock(_setup_fake_green)
    snap = run_with_lock(_probe)

    g = snap["green"]
    a, b = g["arm_a"], g["arm_b"]

    # 断言①：假齐绿场景两臂分叉（同屏可核退回 / 缺口账冻结）
    assert snap["page"]["latch_state"] == OPEN
    assert snap["projection"]["latch_state"] == TRIPPED
    assert a["green"] is False and a["claim"] is False and a["code"] == ga.GREEN_RETRACTED
    assert b["green"] is True and b["claim"] is False and b["frozen"] is True
    assert g["opposite"] is True

    # 断言②：探针 × 水位对敲一致（逐字段同屏）
    ev = a["evidence"]
    assert ev["page_latch"] == snap["page"]["latch_state"]
    assert ev["page_generation"] == snap["page"]["generation"]
    assert ev["projection_latch"] == snap["projection"]["latch_state"]
    assert ev["projection_dirty"] == snap["projection"]["dirty"]
    assert ev["water_level"] == snap["water_level"]
    assert ev["open_gaps"] == snap["open_gaps"]

    # 断言③：不存在「页灯开闩却投影齐绿且无缺口」的长期双观感
    assert a["gap_open"] is True, "假齐绿必须挂缺口"
    assert not (snap["page"]["latch_state"] == OPEN
                and snap["projection"]["latch_state"] == TRIPPED
                and not snap["open_gaps"])

    return {
        "script": "页灯探针_×_投影水位_对敲",
        "page": snap["page"],
        "projection": snap["projection"],
        "water_level": snap["water_level"],
        "open_gaps": snap["open_gaps"],
        "arm_a": {"code": a["code"], "green": a["green"], "claim": a["claim"]},
        "arm_b": {"code": b["code"], "green": b["green"], "claim": b["claim"], "frozen": b["frozen"]},
        "opposite": g["opposite"],
        "fake_green_without_gap": False,
        "verdict": "PASS",
    }


if __name__ == "__main__":
    summary = main()
    print(json.dumps(summary, ensure_ascii=False))
    sys.exit(0 if summary["verdict"] == "PASS" else 1)
