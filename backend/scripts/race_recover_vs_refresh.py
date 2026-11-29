#!/usr/bin/env python
"""抢锁脚本②：恢复外写 与 对读屏刷投影 抢同一板卡行锁。

先真扳闩（页灯=已扳、投影=已扳、开窗），并发跑恢复线程与刷投影(顶已扳)线程，断言：
  - 恢复闸只听页灯（臂 A）：恰有一笔恢复把页灯翻回开闩，世代只 +1；
    页灯开闩后即使投影又被刷成已扳，后续恢复一律 PAGE_NOT_TRIPPED，绝不按投影放行；
  - 刷投影在页灯开闩时顶到已扳 → 必挂待核缺口（可核），收尾纠偏后投影跟页、缺口清零；
  - 同一「投影已扳、页开闩」点，臂 B 纯函数重放=已扳、臂 A 恢复闸=拒开，两臂分开验。
独立连接 + SQLite 库级写锁串行（busy 重试），最后输出 JSON 摘要。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("BARKLATCH_DB", str(Path(tempfile.mkdtemp(prefix="race-r-")) / "race.db"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_common import reset_db, run_with_lock  # noqa: E402
from app.services import latch_service, projection as pj  # noqa: E402
from app.services import latch_authority as auth  # noqa: E402
from app.services.latch_authority import TRIPPED, OPEN  # noqa: E402

BOARD = 1
ROUNDS = 20


def _trip(conn):
    return latch_service.trip_latch_tx(conn, BOARD, "抢锁预置扳闩")


def _recover(conn):
    return latch_service.recover_latch_tx(conn, BOARD, "抢锁恢复")


def _refresh_trip(conn):
    return pj.external_refresh(conn, BOARD, TRIPPED, source="抢锁刷投影")


def main() -> dict:
    reset_db(os.environ["BARKLATCH_DB"])
    run_with_lock(_trip)
    gen_before = run_with_lock(lambda c: pj.get_page(c, BOARD))["feed_generation"]

    recover_outcomes: list[dict] = []
    refresh_gaps = 0

    def worker(kind: str):
        nonlocal refresh_gaps
        for _ in range(ROUNDS):
            if kind == "rec":
                out = run_with_lock(_recover)
                recover_outcomes.append({"allowed": out["allowed"], "code": out["gate"]["code"]})
            else:
                out = run_with_lock(_refresh_trip)
                if out.get("gap"):
                    refresh_gaps += 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(worker, "rec"), pool.submit(worker, "rec"),
                pool.submit(worker, "ref"), pool.submit(worker, "ref")]
        for f in futs:
            f.result()

    allowed = [o for o in recover_outcomes if o["allowed"]]
    denied = [o for o in recover_outcomes if not o["allowed"]]
    # 断言①：恰一笔恢复成功，其余按臂 A 拒开
    assert len(allowed) == 1, recover_outcomes
    assert allowed[0]["code"] == auth.RECOVER_ALLOWED
    assert denied and all(o["code"] == auth.PAGE_NOT_TRIPPED for o in denied), recover_outcomes
    gen_after = run_with_lock(lambda c: pj.get_page(c, BOARD))["feed_generation"]
    assert gen_after == gen_before + 1 == 2  # 世代只 +1，无重复恢复
    # 断言②：页灯开闩后刷投影顶已扳确实挂过缺口
    assert refresh_gaps >= 1

    # 分叉点对照：当前页灯开闩，把投影刷成已扳，臂B=已扳，臂A恢复闸=拒开
    run_with_lock(_refresh_trip)
    page = run_with_lock(lambda c: pj.get_page(c, BOARD))
    proj = run_with_lock(lambda c: pj.get_projection(c, BOARD))
    assert page["latch_state"] == OPEN and proj["latch_state"] == TRIPPED
    arm_b = auth.decide_trip_arm_b(TRIPPED, proj["version"], proj["updated_at"], [])
    arm_a_gate = auth.recover_gate(OPEN)
    assert arm_b.tripped is True
    assert arm_a_gate.code == auth.PAGE_NOT_TRIPPED

    # 收尾纠偏：投影跟页、缺口清零
    run_with_lock(lambda c: pj.reconcile_board(c, BOARD, "抢锁收尾"))
    page = run_with_lock(lambda c: pj.get_page(c, BOARD))
    proj = run_with_lock(lambda c: pj.get_projection(c, BOARD))
    gaps = run_with_lock(lambda c: c.execute(
        "SELECT COUNT(*) AS n FROM projection_gaps WHERE board_id=? AND status='待核'", (BOARD,)
    ).fetchone()["n"])
    assert page["latch_state"] == proj["latch_state"] == OPEN
    assert gaps == 0
    return {
        "script": "恢复_vs_刷投影_抢锁",
        "recover_allowed": len(allowed),
        "recover_denied": len(denied),
        "denied_code": auth.PAGE_NOT_TRIPPED,
        "generation": [gen_before, gen_after],
        "refresh_divergences": refresh_gaps,
        "arm_b_tripped_at_divergence": arm_b.tripped,
        "arm_a_recover_code_at_divergence": arm_a_gate.code,
        "final_page": page["latch_state"],
        "final_projection": proj["latch_state"],
        "open_gaps": gaps,
        "verdict": "PASS",
    }


if __name__ == "__main__":
    summary = main()
    print(json.dumps(summary, ensure_ascii=False))
    sys.exit(0 if summary["verdict"] == "PASS" else 1)
