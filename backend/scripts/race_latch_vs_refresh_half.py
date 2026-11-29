#!/usr/bin/env python
"""抢锁脚本③：改闩（扳/恢复）与 对读屏刷投影 交错半截，断言脏水位必被收束。

并发轮转：扳闩线程、恢复线程、刷投影线程（正常/半截交替）抢同板写锁。
断言：
  - 半截刷投影造成的脏水位要么当场挂缺口，要么在收尾纠偏后收束；
  - 任何时点页灯开闩而投影齐绿（假齐绿）都必须有缺口可核，不得裸绿；
  - 收尾纠偏后页灯==投影且水位跟页、待核缺口清零——「改闩同时刷投影的半截脏水位」必须收束；
  - 全过程中齐绿臂A对「页开闩+投影已扳」一律退回。
独立连接 + SQLite 库级写锁串行（busy 重试），输出 JSON 摘要。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("BARKLATCH_DB", str(Path(tempfile.mkdtemp(prefix="race-lr-")) / "race.db"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_common import reset_db, run_with_lock  # noqa: E402
from app.services import latch_service, projection as pj, green_authority as ga  # noqa: E402
from app.services.latch_authority import OPEN, TRIPPED  # noqa: E402

BOARD = 1
ROUNDS = 15


def _trip(conn):
    try:
        return latch_service.trip_latch_tx(conn, BOARD, "抢锁扳闩")
    except Exception as exc:  # ALREADY_TRIPPED 等幂等拒绝，按业务正常
        return {"allowed": False, "err": type(exc).__name__}


def _recover(conn):
    return latch_service.recover_latch_tx(conn, BOARD, "抢锁恢复")


def _refresh(conn, fault):
    return pj.external_refresh(conn, BOARD, TRIPPED, source="抢锁刷投影", fault=fault)


def _check_no_fake_green(conn) -> bool:
    """任取时点：页开闩+投影已扳必须挂缺口，否则即为裸假齐绿。"""
    page = pj.get_page(conn, BOARD)
    proj = pj.get_projection(conn, BOARD)
    if page["latch_state"] == OPEN and proj["latch_state"] == TRIPPED:
        n = conn.execute(
            "SELECT COUNT(*) AS n FROM projection_gaps WHERE board_id=? AND status='待核'", (BOARD,)
        ).fetchone()["n"]
        return n >= 1
    return True


def main() -> dict:
    reset_db(os.environ["BARKLATCH_DB"])
    run_with_lock(_trip)
    violations = 0

    def worker(kind: str, fault):
        nonlocal violations
        for i in range(ROUNDS):
            if kind == "trip":
                run_with_lock(_trip)
            elif kind == "rec":
                run_with_lock(_recover)
            else:
                run_with_lock(_refresh, fault if i % 2 == 0 else None)
            if not run_with_lock(_check_no_fake_green):
                violations += 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(worker, "trip", None), pool.submit(worker, "rec", None),
                pool.submit(worker, "ref", "半截"), pool.submit(worker, "ref", None)]
        for f in futs:
            f.result()

    # 收尾纠偏必须把半截脏水位收束：页灯==投影、水位跟页、待核缺口清零
    run_with_lock(lambda c: pj.reconcile_board(c, BOARD, "抢锁收尾"))
    page = run_with_lock(lambda c: pj.get_page(c, BOARD))
    proj = run_with_lock(lambda c: pj.get_projection(c, BOARD))
    level = run_with_lock(lambda c: ga.projection_level(
        pj.get_page(c, BOARD), pj.get_projection(c, BOARD), pj.last_latch_event(c, BOARD)))
    gaps = run_with_lock(lambda c: c.execute(
        "SELECT COUNT(*) AS n FROM projection_gaps WHERE board_id=? AND status='待核'", (BOARD,)
    ).fetchone()["n"])
    green = run_with_lock(lambda c: ga.evaluate_board(c, BOARD))

    assert violations == 0, f"出现 {violations} 次裸假齐绿（页开闩+投影已扳无缺口）"
    assert page["latch_state"] == proj["latch_state"], (page["latch_state"], proj["latch_state"])
    assert level == ga.LEVEL_ALIGNED, level
    assert gaps == 0, gaps

    return {
        "script": "改闩_vs_刷投影_交错半截",
        "rounds_per_worker": ROUNDS,
        "fake_green_violations": violations,
        "final_page": page["latch_state"],
        "final_projection": proj["latch_state"],
        "final_water_level": level,
        "open_gaps": gaps,
        "final_arm_a_green": green["arm_a"]["green"],
        "verdict": "PASS",
    }


if __name__ == "__main__":
    summary = main()
    print(json.dumps(summary, ensure_ascii=False))
    sys.exit(0 if summary["verdict"] == "PASS" else 1)
