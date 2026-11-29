"""六类夹具场景 + 双臂分叉 + 四入口复现 + 脏回滚 + 再领先。"""
from __future__ import annotations

import pytest

from app.db import db
from app.services.latch_authority import OPEN, TRIPPED
from app.services import latch_authority as auth
from conftest import page_state, proj_state, open_gaps, decide


def _open_forbid_window(board_id: int = 1) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO reset_windows(board_id, status, opened_at, closes_at, forbid_write)"
            " VALUES (?,'开窗','2026-11-29T00:00:00+00:00','2026-11-29T00:05:00+00:00',1)",
            (board_id,),
        )


def test_01_手改闩后再刷投影_缺口与臂A放行(client):
    """夹具1：手改页灯到已扳（投影仍开闩），再把投影也刷成已扳——分歧→收敛全过程。"""
    # 手改页灯已扳，投影仍开闩 → 挂缺口
    r = client.post("/api/闩/手改页灯", json={"board_id": 1, "latch_state": TRIPPED})
    assert r.status_code == 200
    assert page_state(client) == TRIPPED and proj_state(client) == OPEN
    assert len(open_gaps(client)) == 1
    d = decide(client)
    assert d["diverged"] is True
    # 臂A听页灯=已扳；臂B听投影=开闩 → 两臂结论必须分开且相反
    assert d["arm_a"]["tripped"] is True and d["arm_b"]["tripped"] is False
    # 运行时写闸按臂A：页灯已扳 → 拒写 PAGE_LATCH_TRIPPED（不是按投影放行）
    w = client.post("/api/写口/试写", json={"board_id": 1, "payload": "x", "reconcile": False})
    assert w.status_code == 409 and auth.PAGE_LATCH_TRIPPED in w.json()["gate"]["code"]
    # 再刷投影到已扳 → 分歧消除，缺口被自动收口（刷投影内部检测一致不另关，需纠偏收口）
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    assert proj_state(client) == TRIPPED
    client.post("/api/投影桶/纠偏", json={"board_id": 1})
    assert open_gaps(client) == []
    assert decide(client)["diverged"] is False


def test_02_先刷投影再改闩_投影已扳页开闩不得按已扳拒写(client):
    """夹具2 + 核心禁令：投影已扳、页灯开闩时，写口必须放行、恢复必须拒开，且挂缺口可核。"""
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    assert proj_state(client) == TRIPPED and page_state(client) == OPEN
    gaps = open_gaps(client)
    assert len(gaps) == 1  # 页灯缺口可核
    d = decide(client)
    # 两臂分叉：臂A(页灯)=未扳，臂B(投影)=已扳
    assert d["arm_a"]["tripped"] is False and d["arm_b"]["tripped"] is True
    # 写口按臂A放行（带 reconcile=False 才能在分歧态直接观察闸口）
    w = client.post("/api/写口/试写", json={"board_id": 1, "payload": "cfg=1", "reconcile": False})
    assert w.status_code == 200
    assert w.json()["gate"]["code"] == auth.WRITE_ALLOWED
    assert w.json()["attempt"]["code"] == auth.WRITE_ALLOWED
    # 恢复外写按臂A拒开（页灯未扳，投影已扳不算数）
    rec = client.post("/api/闩/恢复", json={"board_id": 1})
    assert rec.status_code == 409 and auth.PAGE_NOT_TRIPPED in rec.json()["gate"]["code"]


def test_03_双人同改闩与刷投影_无长期双观感(client):
    """夹具3：页灯已扳 + 投影仍开闩的双人分歧，写口自动纠偏后两边一致、缺口收口。"""
    client.post("/api/闩/手改页灯", json={"board_id": 1, "latch_state": TRIPPED})
    assert page_state(client) == TRIPPED and proj_state(client) == OPEN
    # 写口默认 reconcile=True：先纠偏再判定
    w = client.post("/api/写口/试写", json={"board_id": 1, "payload": "y"})
    assert w.status_code == 409  # 纠偏后页灯仍已扳 → 拒写
    assert proj_state(client) == TRIPPED  # 投影已回拉跟页
    assert open_gaps(client) == []
    assert decide(client)["diverged"] is False


def test_04_半截投影桶脏_扳闩同笔回滚(client):
    """夹具4a：扳闩物化故障注入 → 页灯与投影都停在改前，仅留脏回滚审计。"""
    before_page, before_proj = page_state(client), proj_state(client)
    r = client.post("/api/闩/扳闩", json={"board_id": 1, "reason": "故障", "fault": "物化失败"})
    assert r.status_code == 500
    assert page_state(client) == before_page == OPEN
    assert proj_state(client) == before_proj == OPEN
    # 没有开窗、没有漏喂挂账（整笔回滚）
    assert client.get("/api/复位窗?board_id=1").json() == []
    assert [m for m in client.get("/api/漏喂?board_id=1").json() if m["status"] == "待补"] == []
    kinds = [e["kind"] for e in client.get("/api/事件").json()]
    assert "脏回滚" in kinds


def test_05_半截刷投影脏桶_挂缺口且可纠偏(client):
    """夹具4b：半截刷投影留脏桶，挂缺口；纠偏后脏位清零、跟页。"""
    client.post("/api/投影桶/刷投影",
                json={"board_id": 1, "latch_state": TRIPPED, "fault": "半截"})
    detail = client.get("/api/投影桶/1").json()
    assert detail["projection"]["dirty"] == 1
    assert len(open_gaps(client)) == 1
    rec = client.post("/api/投影桶/纠偏", json={"board_id": 1})
    assert rec.json()["result"]["changed"] is True
    after = client.get("/api/投影桶/1").json()
    assert after["projection"]["latch_state"] == OPEN
    assert after["projection"]["dirty"] == 0
    assert open_gaps(client) == []


def test_06_投影已扳开窗仍在_纠偏前后旁读各一次(client):
    """夹具5：扳闩(开窗)→恢复(页灯开闩)但投影被刷回已扳；纠偏前后旁读，窗仍主导禁写。"""
    client.post("/api/闩/扳闩", json={"board_id": 1})  # 页灯=已扳, 开窗
    client.post("/api/闩/恢复", json={"board_id": 1})   # 页灯=开闩, 关窗, 投影=开闩
    # 人为再开一个禁写窗并刷脏投影，制造「投影已扳、页开闩、窗在」
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    _open_forbid_window(1)
    before = decide(client)  # 旁读①（纠偏前）
    assert before["diverged"] is True
    assert before["window_forbid"] is True
    w1 = client.post("/api/写口/试写", json={"board_id": 1, "payload": "z", "reconcile": False})
    assert w1.status_code == 409 and auth.RESET_WINDOW_FORBID in w1.json()["gate"]["code"]
    client.post("/api/投影桶/纠偏", json={"board_id": 1})
    after = decide(client)  # 旁读②（纠偏后）
    assert after["diverged"] is False
    assert after["projection"]["latch_state"] == OPEN
    # 窗仍在 → 仍按复位窗禁写，而非页灯已扳
    w2 = client.post("/api/写口/试写", json={"board_id": 1, "payload": "z", "reconcile": False})
    assert w2.status_code == 409 and auth.RESET_WINDOW_FORBID in w2.json()["gate"]["code"]


def test_07_缺口关闭后投影再领先一次_重新挂账(client):
    """夹具6：缺口已收口后，投影再次领先页灯，必须重新挂新缺口而非静默。"""
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    client.post("/api/投影桶/纠偏", json={"board_id": 1})
    assert open_gaps(client) == []
    client.post("/api/投影桶/刷投影", json={"board_id": 1, "latch_state": TRIPPED})
    gaps = open_gaps(client)
    assert len(gaps) == 1 and gaps[0]["projection_latch"] == TRIPPED
    assert decide(client)["diverged"] is True


def test_08_四入口各自复现冲突(client):
    """板卡册改闩/对读屏刷投影/写口试放行/恢复钮试开 四条入口都能复现「投影已扳页开闩」。"""
    # 入口1：对读屏刷投影制造分歧
    client.post("/api/投影桶/刷投影", json={"board_id": 2, "latch_state": TRIPPED})
    # 入口2：板卡册视角（页灯事实）确认仍开闩
    assert page_state(client, 2) == OPEN and proj_state(client, 2) == TRIPPED
    # 入口3：写口试放行 → 臂A放行
    w = client.post("/api/写口/试写", json={"board_id": 2, "payload": "p", "reconcile": False})
    assert w.status_code == 200 and w.json()["gate"]["code"] == auth.WRITE_ALLOWED
    # 入口4：恢复钮试开 → 臂A拒开
    r = client.post("/api/闩/恢复", json={"board_id": 2})
    assert r.status_code == 409 and auth.PAGE_NOT_TRIPPED in r.json()["gate"]["code"]
    # 板卡册手改闩入口也能造分歧（反向）
    client.post("/api/闩/手改页灯", json={"board_id": 3, "latch_state": TRIPPED})
    assert page_state(client, 3) == TRIPPED and proj_state(client, 3) == OPEN


def test_09_扳闩恢复同事务物化_投影与页灯同态(client):
    """正常路径：扳闩/恢复后投影与页灯同笔更新，无缺口。"""
    client.post("/api/闩/扳闩", json={"board_id": 1})
    assert page_state(client) == TRIPPED and proj_state(client) == TRIPPED
    assert open_gaps(client) == []
    client.post("/api/闩/恢复", json={"board_id": 1})
    assert page_state(client) == OPEN and proj_state(client) == OPEN
    assert open_gaps(client) == []


def test_10_界面无臂选型_运行时臂固定A(client):
    """落臂后不得再弹选型：API 只暴露固定臂，无切换端点。"""
    d = decide(client)
    assert d["runtime_arm"] == "A"
    paths = {r.path for r in client.app.routes}
    assert not any("臂" in p and "切换" in p for p in paths)
    snap = client.get("/api/对读").json()
    assert snap["权威臂"] == "A"


def test_11_拒写码三分且落库(client):
    """RESET_WINDOW_FORBID / PAGE_LATCH_TRIPPED / WRITE_ALLOWED 可区分并持久化。"""
    client.post("/api/写口/试写", json={"board_id": 1, "payload": "ok"})  # 放行
    _open_forbid_window(1)                                                 # 仅开禁写窗（页灯仍开闩）
    w = client.post("/api/写口/试写", json={"board_id": 1, "payload": "win", "reconcile": False})
    assert w.status_code == 409 and auth.RESET_WINDOW_FORBID in w.json()["gate"]["code"]
    with db() as conn:  # 关窗，避免干扰后续已扳判定
        conn.execute("UPDATE reset_windows SET status='关窗' WHERE board_id=1 AND status='开窗'")
    client.post("/api/闩/手改页灯", json={"board_id": 1, "latch_state": TRIPPED})
    client.post("/api/投影桶/纠偏", json={"board_id": 1})
    client.post("/api/写口/试写", json={"board_id": 1, "payload": "latch"})  # 页灯已扳
    codes = [r["code"] for r in client.get("/api/写口?board_id=1").json()]
    assert auth.WRITE_ALLOWED in codes
    assert auth.RESET_WINDOW_FORBID in codes
    assert auth.PAGE_LATCH_TRIPPED in codes
