"""投影齐绿端到端：假齐绿断言、改闩刷投影半截、页灯探针与投影水位对敲。

保护正确性不变项：投影齐绿不得与页灯 ∪ 投影水位 ∪ 写口回执长期各说各话。
"""
from __future__ import annotations

from app.db import db
from app.services.latch_authority import OPEN, TRIPPED
from app.services import green_authority as ga


def _green(client, board_id=1):
    return client.get(f"/api/对读/齐绿/{board_id}").json()


def test_假齐绿被退回且无缺口不得长期双观感(client):
    """投影刷成齐绿、页灯开闩：齐绿读侧必须退回并钉缺口（不得只改投影色值）。"""
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    g = _green(client)
    assert g["runtime_arm"] == "A"
    assert g["arm_a"]["green"] is False and g["arm_a"]["claim"] is False
    assert g["arm_a"]["code"] == ga.GREEN_RETRACTED
    assert g["arm_b"]["green"] is True and g["arm_b"]["claim"] is False
    assert g["diverged"] is True and g["opposite"] is True
    # 缺口可核：网页开闩+投影已扳必须有一条待核缺口
    gaps = [x for x in client.get("/api/投影缺口?board_id=1").json() if x["status"] == "待核"]
    assert len(gaps) == 1


def test_写口拒写条跟缺口不与假齐绿各说各话(client):
    """页开闩 + 投影齐绿：写口放行，回执里齐绿为退回且缺口在，不得按假齐绿拒写。"""
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    w = client.post("/api/写口/试写", json={"board_id": 1, "payload": "x", "reconcile": False})
    assert w.status_code == 200
    body = w.json()
    assert body["gate"]["code"] == "WRITE_ALLOWED"
    assert body["green"]["arm_a"]["green"] is False
    assert body["green"]["arm_a"]["gap_open"] is True
    # 缺口未关时写口拒写条（这里齐绿）不得消失
    assert body["green"]["runtime"]["gap_open"] is True


def test_改闩刷投影交错半截_脏水位冻结(client):
    """先扳闩（页/投影同绿），再半截刷投影留脏：水位拧花 → 齐绿冻结、缺口钉住。"""
    client.post("/api/闩/扳闩", json={"board_id": 1})
    client.post("/api/投影桶/刷投影",
                json={"board_id": 1, "latch_state": TRIPPED, "fault": "半截"})
    g = _green(client)
    assert "半截脏" in g["arm_a"]["evidence"]["water_level"]
    assert g["arm_a"]["green"] is False and g["arm_a"]["frozen"] is True
    assert g["arm_a"]["gap_open"] is True
    # 同色脏水位：状态字符串相同，但刷投影仍必须钉缺口（不得因同色而静默）
    gaps = [x for x in client.get("/api/投影缺口?board_id=1").json() if x["status"] == "待核"]
    assert len(gaps) >= 1


def test_缺口关闭后投影再领先一次_重新退回(client):
    """缺口收口后投影再次领先：齐绿必须再次退回并重新挂账。"""
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    client.post("/api/投影桶/纠偏", json={"board_id": 1})
    assert _green(client)["arm_a"]["gap_open"] is False
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    g = _green(client)
    assert g["arm_a"]["code"] == ga.GREEN_RETRACTED and g["arm_a"]["gap_open"] is True


def test_恢复钮不偷放开_页开闩投影齐绿仍拒开(client):
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    r = client.post("/api/闩/恢复", json={"board_id": 1})
    assert r.status_code == 409
    assert r.json()["gate"]["code"] == "PAGE_NOT_TRIPPED"
    # 齐绿读侧同样不算已扳成功
    assert _green(client)["arm_a"]["claim"] is False


def test_投影戳过期_页灯回写夹具(client):
    """夹具：扳闩后手动把页灯回写成开闩（不物化投影），投影戳落后 → 戳过期。"""
    client.post("/api/闩/扳闩", json={"board_id": 1})
    # 手改页灯回开闩（不物化投影），随后投影被外部刷回已扳
    client.post("/api/闩/手改页灯", json={"board_id": 1, "latch_state": OPEN})
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    # 人为让投影戳早于末笔闩事件，模拟对读屏陈旧戳
    with db() as conn:
        conn.execute(
            "UPDATE latch_projection SET updated_at='2000-01-01T00:00:00+00:00' WHERE board_id=1"
        )
    g = _green(client)
    assert "戳过期" in g["arm_a"]["evidence"]["water_level"]
    assert g["arm_a"]["green"] is False and g["arm_a"]["frozen"] is True


def test_页灯探针与投影水位对敲_同屏一致(client):
    """闩态列探针（/对读/板）与投影水位必须同屏一致，不得各说各话。"""
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    board_view = client.get("/api/对读/板/1").json()
    board_green = board_view["齐绿判定"]
    probe = _green(client)
    assert board_green["arm_a"]["code"] == probe["arm_a"]["code"]
    assert (board_green["arm_a"]["evidence"]["water_level"]
            == probe["arm_a"]["evidence"]["water_level"])
    # 板卡册页灯与投影桶状态与齐绿证据一致
    assert board_green["evidence"]["page_latch"] == board_view["板"]["latch_state"]
    assert board_green["evidence"]["projection_latch"] == board_view["投影桶"]["latch_state"]


def test_对读总览不再伪造固定齐绿(client):
    """旧的固定 PAINT（投影齐/已扳闩/缺口0）必须消失：总览按真值计数。"""
    snap = client.get("/api/对读").json()
    # 全仓初始开闩无缺口，不可能全绿
    assert snap["齐绿臂"] == "A"
    assert snap["counts"].get("齐绿", 0) == 0
    # 无假齐绿 → 不变量成立
    assert snap["surface_ok"] is True
    # 每板都有真值判定
    assert snap["齐绿判定"]


def test_假齐绿有缺口可核时不变量仍成立(client):
    """退回但挂了缺口是可运维态：surface_ok 只否决「裸假齐绿」。"""
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    snap = client.get("/api/对读").json()
    assert snap["counts"]["退回"] >= 1 and snap["counts"]["缺口"] >= 1
    assert snap["surface_ok"] is True  # 有缺口可核，不变量未被破坏


def test_列表端点不被伪造面替换(client):
    """只读列表端点（复位窗/写口）必须仍返回列表，不得被伪造 surface 面覆盖。"""
    assert isinstance(client.get("/api/复位窗").json(), list)
    assert isinstance(client.get("/api/写口").json(), list)
    assert isinstance(client.get("/api/漏喂").json(), list)
