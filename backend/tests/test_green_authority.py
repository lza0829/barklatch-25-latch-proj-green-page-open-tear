"""投影「齐绿」成功色两臂单测：同一场景两臂结论必须分开且相反，落臂后不许再换。

覆盖用户点名的全部场景：
- 投影齐绿页开闩（假齐绿 → 臂A退回、臂B冻结）
- 页完好投影灰
- 投影戳过期页被回写
- 改闩与刷投影交错半截（脏水位）
- 缺口关闭后投影再领先一次
- 恢复钮是否偷放开
"""
from __future__ import annotations

from app.services import green_authority as ga
from app.services.latch_authority import OPEN, TRIPPED


def _page(state=OPEN, gen=1):
    return {"latch_state": state, "feed_generation": gen}


def _proj(state=TRIPPED, gen=1, dirty=0, version=3, updated_at="2026-11-29T00:00:05+00:00"):
    return {"latch_state": state, "generation": gen, "dirty": dirty,
            "version": version, "updated_at": updated_at}


def _gap(gid=1):
    return [{"id": gid, "status": "待核"}]


def test_页灯开闩投影齐绿_两臂相反():
    """核心禁令：投影齐绿、页仍开闩 → 臂A退回（不算成功），臂B色块保留但宣称冻结。"""
    out = ga.evaluate(_page(OPEN, 2), _proj(TRIPPED, 2), _gap(), None, None)
    assert out["runtime_arm"] == "A"
    a, b = out["arm_a"], out["arm_b"]
    assert a["green"] is False and a["claim"] is False and a["code"] == ga.GREEN_RETRACTED
    assert b["green"] is True and b["claim"] is False and b["frozen"] is True
    assert out["opposite"] is True and out["diverged"] is True


def test_页灯开闩投影齐绿_无缺口则需钉缺口():
    """臂A退回时必须有缺口可核，否则就是长期假齐绿双观感。"""
    out = ga.evaluate(_page(OPEN, 2), _proj(TRIPPED, 2), [], None, None)
    a = out["arm_a"]
    assert a["code"] == ga.GREEN_RETRACTED and a["gap_required"] is True and a["gap_open"] is False
    # 运维侧据此补钉缺口；本纯函数不写库，只标必须钉。


def test_页完好投影灰():
    """页灯已扳但投影未跟上：齐绿不成立，臂A判灰/冻结并要求缺口。"""
    out = ga.evaluate(_page(TRIPPED, 2), _proj(OPEN, 2), _gap(), None, None)
    assert out["arm_a"]["green"] is False
    assert out["arm_a"]["code"] == ga.GREEN_GRAY
    assert out["arm_a"]["gap_required"] is True


def test_投影戳过期页被回写():
    """页灯回写（末笔闩事件晚于投影戳）→ 水位标戳过期，齐绿冻结。"""
    page = _page(TRIPPED, 2)
    proj = _proj(TRIPPED, 2, updated_at="2026-11-29T00:00:01+00:00")
    latch = {"action": "扳闩", "at": "2026-11-29T00:00:09+00:00"}
    out = ga.evaluate(page, proj, [], None, None, latch)
    assert "戳过期" in out["arm_a"]["evidence"]["water_level"]
    assert out["arm_a"]["green"] is False and out["arm_a"]["code"] == ga.GREEN_FROZEN


def test_改闩与刷投影交错半截():
    """半截脏水位：状态碰巧同色也不得齐绿，必须冻结且钉缺口。"""
    page = _page(TRIPPED, 2)
    proj = _proj(TRIPPED, 2, dirty=1)
    out = ga.evaluate(page, proj, _gap(), None, None)
    assert out["arm_a"]["evidence"]["water_level"] != ga.LEVEL_ALIGNED
    assert "半截脏" in out["arm_a"]["evidence"]["water_level"]
    assert out["arm_a"]["green"] is False and out["arm_a"]["frozen"] is True


def test_缺口关闭后投影再领先一次():
    """缺口已收口（无 open_gaps），投影再次领先页灯：必须重新判退回/冻结，不得静默绿。"""
    clean = ga.evaluate(_page(OPEN, 2), _proj(OPEN, 2), [], None, None)
    assert clean["arm_a"]["code"] == ga.GREEN_GRAY  # 两侧同为开闩，本就无齐绿
    lead = ga.evaluate(_page(OPEN, 2), _proj(TRIPPED, 2), [], None, None)
    assert lead["arm_a"]["code"] == ga.GREEN_RETRACTED
    assert lead["arm_a"]["gap_required"] is True


def test_证据齐绿可重放():
    """四路证据同屏一致（页灯已扳、水位跟页、无缺口、写口/旁读一致）才可齐绿。"""
    out = ga.evaluate(_page(TRIPPED, 2), _proj(TRIPPED, 2), [], None, None)
    assert out["arm_a"]["green"] is True and out["arm_a"]["claim"] is True
    assert out["arm_a"]["code"] == ga.GREEN_OK
    assert out["arm_b"]["green"] is True and out["arm_b"]["claim"] is True
    assert out["diverged"] is False


def test_恢复钮不偷放开():
    """页灯开闩、投影齐绿时，恢复钮可用性由运行时页灯闸决定（不得按投影放开）。"""
    from app.services import latch_authority as auth
    assert auth.recover_gate(OPEN).code == auth.PAGE_NOT_TRIPPED
    out = ga.evaluate(_page(OPEN, 2), _proj(TRIPPED, 2), _gap(), None, None)
    # 齐绿臂A同样不把该场景当已扳成功
    assert out["arm_a"]["claim"] is False


def test_运行时齐绿臂固定A_无切换():
    assert ga.RUNTIME_GREEN_ARM == "A"
    assert set(ga.GREEN_ARM_NAME) == {"A", "B"}
