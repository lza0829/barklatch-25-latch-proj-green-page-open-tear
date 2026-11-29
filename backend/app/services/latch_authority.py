"""闩态权威判定：臂 A（页灯，运行时唯一）与臂 B（投影戳，对照重放）。

两臂都是纯函数，输入为同一时点的页灯事实、投影戳与事件史，
输出可分开验证的「此刻算不算已扳」结论与依据。运行时写闸只采用臂 A。
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

OPEN = "开闩"
TRIPPED = "已扳闩"

# 运行时落臂
RUNTIME_ARM = "A"
ARM_NAME = {"A": "以板卡册闩态灯为准", "B": "以对读屏闩投影戳为准"}

# 写口回执码
WRITE_ALLOWED = "WRITE_ALLOWED"
RESET_WINDOW_FORBID = "RESET_WINDOW_FORBID"
PAGE_LATCH_TRIPPED = "PAGE_LATCH_TRIPPED"
# 恢复闸回执码
RECOVER_ALLOWED = "RECOVER_ALLOWED"
PAGE_NOT_TRIPPED = "PAGE_NOT_TRIPPED"


@dataclass
class Decision:
    arm: str
    tripped: bool
    basis: str
    code: str
    detail: str

    def as_dict(self) -> dict:
        return asdict(self)


def decide_trip_arm_a(page_latch: str, page_generation: int, last_latch_action: dict | None) -> Decision:
    """臂 A：只听板卡册页灯。投影桶任何状态都不参与。"""
    tripped = page_latch == TRIPPED
    basis = (
        f"页灯 latch_state={page_latch} generation={page_generation}"
        + (f"；末笔闩事件={last_latch_action['action']}@{last_latch_action['at']}"
           if last_latch_action else "；无闩事件")
    )
    code = PAGE_LATCH_TRIPPED if tripped else WRITE_ALLOWED
    return Decision(
        arm="A",
        tripped=tripped,
        basis=basis,
        code=code,
        detail="页灯已扳，按已扳处理" if tripped else "页灯开闩，投影即使已扳也不得按已扳拒写",
    )


def decide_trip_arm_b(
    projection_state: str | None,
    projection_version: int | None,
    projection_updated_at: str | None,
    projection_event_tail: list[dict] | None,
) -> Decision:
    """臂 B（对照）：只听投影戳。页灯不参与；页灯缺口须可核。"""
    if projection_state is None:
        return Decision(
            arm="B",
            tripped=False,
            basis="投影桶无记录，视同未扳",
            code=WRITE_ALLOWED,
            detail="无投影戳",
        )
    tripped = projection_state == TRIPPED
    tail = projection_event_tail or []
    last_log = tail[0] if tail else None
    basis = (
        f"投影戳 latch_state={projection_state} version={projection_version} updated_at={projection_updated_at}"
        + (f"；末笔投影事件={last_log['kind']}@{last_log['at']}" if last_log else "；无投影事件痕")
    )
    code = PAGE_LATCH_TRIPPED if tripped else WRITE_ALLOWED
    return Decision(
        arm="B",
        tripped=tripped,
        basis=basis,
        code=code,
        detail="投影已扳，按已扳处理（页灯可滞后但须挂缺口）" if tripped else "投影未扳",
    )


def write_gate(
    page_latch: str,
    page_generation: int,
    last_latch_action: dict | None,
    window_forbid: bool,
) -> Decision:
    """运行时业务写口闸口（固定臂 A）。复位窗禁写优先于已扳判定。"""
    if window_forbid:
        return Decision(
            arm=RUNTIME_ARM,
            tripped=True,
            basis=f"复位窗开窗且 forbid_write=1；页灯={page_latch}",
            code=RESET_WINDOW_FORBID,
            detail="复位窗内禁业务写",
        )
    d = decide_trip_arm_a(page_latch, page_generation, last_latch_action)
    return d


def recover_gate(page_latch: str) -> Decision:
    """运行时恢复外写闸口（固定臂 A）：只听页灯是否已扳。"""
    if page_latch != TRIPPED:
        return Decision(
            arm=RUNTIME_ARM,
            tripped=False,
            basis=f"页灯 latch_state={page_latch}",
            code=PAGE_NOT_TRIPPED,
            detail="页灯未扳，恢复外写拒开；投影已扳不构成恢复条件",
        )
    return Decision(
        arm=RUNTIME_ARM,
        tripped=True,
        basis=f"页灯 latch_state={page_latch}",
        code=RECOVER_ALLOWED,
        detail="页灯已扳，恢复外写放行",
    )
