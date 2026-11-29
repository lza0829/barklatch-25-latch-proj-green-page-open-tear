#!/usr/bin/env python
"""抢锁脚本①：业务写口 与 对读屏刷投影 抢同一板卡行锁。

构造「投影已扳、页灯开闩」后并发放刷投影线程与试写线程，断言：
  - 每一笔写都按臂 A 放行 WRITE_ALLOWED，绝不因投影已扳而拒写；
  - 写库中永不出现 PAGE_LATCH_TRIPPED；
  - 同一点位臂 B 纯函数重放结论为已扳——两臂分叉可分开验；
  - 全部线程结束后做一次纠偏，页灯==投影，无待核缺口（不长期各说各话）。
独立连接 + SQLite 库级写锁串行（busy 重试），最后输出 JSON 摘要。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# 必须在 import app 之前定库路径（config 在 import 时定型）
os.environ.setdefault("BARKLATCH_DB", str(Path(tempfile.mkdtemp(prefix="race-w-")) / "race.db"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_common import reset_db, run_with_lock  # noqa: E402
from app.services import write_service, projection as pj  # noqa: E402
from app.services import latch_authority as auth  # noqa: E402
from app.services.latch_authority import TRIPPED  # noqa: E402

BOARD = 1
ROUNDS = 20


def _refresh(conn):
    return pj.external_refresh(conn, BOARD, TRIPPED, source="抢锁刷投影")


def _write(conn):
    return write_service.attempt_write(conn, BOARD, "race-payload", reconcile_first=False)


def main() -> dict:
    reset_db(os.environ["BARKLATCH_DB"])
    # 预置分歧：投影已扳、页灯开闩（挂缺口可核）
    run_with_lock(_refresh)
    arm_a = auth.decide_trip_arm_a("开闩", 1, None)
    arm_b = auth.decide_trip_arm_b(TRIPPED, 1, None, [])
    assert arm_a.tripped is False and arm_b.tripped is True, "两臂在分歧点必须分叉"

    write_codes: list[str] = []
    refresh_versions: list[int] = []

    def worker(kind: str):
        for _ in range(ROUNDS):
            if kind == "w":
                out = run_with_lock(_write)
                write_codes.append(out["gate"]["code"])
            else:
                out = run_with_lock(_refresh)
                refresh_versions.append(out["version"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(worker, "w"), pool.submit(worker, "w"),
                pool.submit(worker, "r"), pool.submit(worker, "r")]
        for f in futs:
            f.result()

    # 断言①：全部写按臂 A 放行
    assert write_codes and all(c == auth.WRITE_ALLOWED for c in write_codes), write_codes
    assert auth.PAGE_LATCH_TRIPPED not in write_codes
    # 断言②：每次刷投影都生成唯一新版本（无脏写覆盖/丢更新）；跨线程采集顺序不保证单调
    assert len(refresh_versions) == 2 * ROUNDS
    assert len(set(refresh_versions)) == len(refresh_versions)
    final_proj = run_with_lock(lambda c: pj.get_projection(c, BOARD))
    assert final_proj["version"] >= max(refresh_versions)

    # 终态收敛：一次纠偏后页灯与投影一致、缺口收口
    run_with_lock(lambda c: pj.reconcile_board(c, BOARD, "抢锁收尾"))
    page = run_with_lock(lambda c: pj.get_page(c, BOARD))
    proj = run_with_lock(lambda c: pj.get_projection(c, BOARD))
    gaps = run_with_lock(lambda c: c.execute(
        "SELECT COUNT(*) AS n FROM projection_gaps WHERE board_id=? AND status='待核'", (BOARD,)
    ).fetchone()["n"])
    assert page["latch_state"] == proj["latch_state"] == "开闩"
    assert gaps == 0
    return {
        "script": "写口_vs_刷投影_抢锁",
        "writes": len(write_codes),
        "write_codes": sorted(set(write_codes)),
        "refreshes": len(refresh_versions),
        "arm_a_tripped_at_divergence": arm_a.tripped,
        "arm_b_tripped_at_divergence": arm_b.tripped,
        "final_page": page["latch_state"],
        "final_projection": proj["latch_state"],
        "open_gaps": gaps,
        "verdict": "PASS",
    }


if __name__ == "__main__":
    summary = main()
    print(json.dumps(summary, ensure_ascii=False))
    sys.exit(0 if summary["verdict"] == "PASS" else 1)
