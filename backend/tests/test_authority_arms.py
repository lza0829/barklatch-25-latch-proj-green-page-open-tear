"""双臂纯函数单测：同一「投影已扳、页开闩」时点，两臂结论必须可分开且相反。"""
from __future__ import annotations

from app.services import latch_authority as auth


def test_臂A只听页灯_投影已扳也不按已扳():
    a = auth.decide_trip_arm_a(auth.OPEN, 3, None)
    assert a.arm == "A" and a.tripped is False and a.code == auth.WRITE_ALLOWED
    a2 = auth.decide_trip_arm_a(auth.TRIPPED, 3, {"action": "扳闩", "at": "t"})
    assert a2.tripped is True and a2.code == auth.PAGE_LATCH_TRIPPED


def test_臂B只听投影戳_页灯不参与():
    b = auth.decide_trip_arm_b(auth.TRIPPED, 5, "t", [])
    assert b.arm == "B" and b.tripped is True and b.code == auth.PAGE_LATCH_TRIPPED
    b0 = auth.decide_trip_arm_b(None, None, None, None)
    assert b0.tripped is False
    b_open = auth.decide_trip_arm_b(auth.OPEN, 1, "t", [])
    assert b_open.tripped is False


def test_分歧点两臂结论相反且可重放():
    # 同一时点：页灯开闩、投影已扳
    a = auth.decide_trip_arm_a(auth.OPEN, 1, None)
    b = auth.decide_trip_arm_b(auth.TRIPPED, 2, "t", [{"kind": "刷投影", "at": "t"}])
    assert a.tripped is False and b.tripped is True
    assert a.arm != b.arm and a.code != b.code


def test_写闸_复位窗优先于已扳判定():
    g = auth.write_gate(auth.OPEN, 1, None, window_forbid=True)
    assert g.code == auth.RESET_WINDOW_FORBID
    g2 = auth.write_gate(auth.TRIPPED, 1, None, window_forbid=False)
    assert g2.code == auth.PAGE_LATCH_TRIPPED
    g3 = auth.write_gate(auth.OPEN, 1, None, window_forbid=False)
    assert g3.code == auth.WRITE_ALLOWED


def test_恢复闸只听页灯():
    assert auth.recover_gate(auth.OPEN).code == auth.PAGE_NOT_TRIPPED
    assert auth.recover_gate(auth.TRIPPED).code == auth.RECOVER_ALLOWED


def test_运行时臂固定A_无运行时切换():
    assert auth.RUNTIME_ARM == "A"
    assert set(auth.ARM_NAME) == {"A", "B"}
