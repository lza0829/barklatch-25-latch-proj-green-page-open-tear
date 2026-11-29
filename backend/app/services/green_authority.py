"""对读投影「齐绿」成功色判定：收口臂 A（同屏可核，运行时唯一）与臂 B（缺口账，对照重放）。

事故背景：对读屏把投影色块刷成「已扳闩 / 投影齐」的绿色成功色，而板卡册页灯仍「开闩」；
写口拒写码、恢复钮可用性、事件纠偏行各自跟着不同的证据走，形成「假齐绿」长期双观感。

本模块只回答一件事：**投影齐绿是否算已扳成功**。
「已扳判定听页灯还是听投影」是另一个问题域（见 docs/adr-0001-latch-authority.md），
本模块不重开那一题；运行时写闸仍由 latch_authority 的臂 A（页灯）裁定。

两臂：
- 臂 A（运行时唯一臂）：以页灯 ∪ 投影水位 ∪ 写口回执 ∪ 开窗旁读同屏可核为准。
  齐绿宣称必须能由这些证据重放；页灯仍开闩，就把投影齐绿退回。
- 臂 B（对照重放，不进运行时）：以闩对齐缺口账为准。
  投影色块可先绿，但页灯开闩或水位拧花时必须钉住闩对齐缺口并冻结齐绿宣称；
  缺口未结清前，齐绿不算已扳成功，写口也不得按投影假齐绿拒写或放行错位。

同一「投影已扳齐绿、页仍开闩」场景下，两臂结论必须相反且可分开重放。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

OPEN = "开闩"
TRIPPED = "已扳闩"

# 收口臂：落定后全仓只走这一臂，界面不弹选型，不提供切换入口。
RUNTIME_GREEN_ARM = "A"
GREEN_ARM_NAME = {
    "A": "以页灯∪投影水位∪写口回执∪开窗旁读同屏可核为准",
    "B": "以闩对齐缺口账为准",
}

# 齐绿判定码（只描述「成功色/宣称」是否成立，不是写闸回执码）
GREEN_OK = "GREEN_OK"                # 证据同屏一致，齐绿可重放
GREEN_GRAY = "GREEN_GRAY"            # 本就不该绿（页开闩且投影未齐，或页已扳而投影灰）
GREEN_RETRACTED = "GREEN_RETRACTED"  # 假齐绿被退回（页仍开闩而投影曾绿）
GREEN_FROZEN = "GREEN_FROZEN"        # 水位拧花或缺口未结清，冻结齐绿宣称

# 投影水位（water level）取值
LEVEL_ALIGNED = "跟页"
LEVEL_STATE = "状态分歧"
LEVEL_DIRTY = "半截脏"
LEVEL_GENERATION = "世代错位"
LEVEL_STALE = "戳过期"
LEVEL_MISSING = "缺账"


@dataclass
class GreenDecision:
    arm: str
    green: bool          # 色块是否可显示为齐绿
    claim: bool          # 齐绿是否算「已扳成功」（可被写口/恢复/事件纠偏引用）
    frozen: bool         # 宣称被冻结（水位/缺口未结清）
    gap_required: bool   # 该场景是否必须钉闩对齐缺口
    gap_open: bool       # 当前是否已有未结清缺口
    code: str
    basis: str
    detail: str
    evidence: dict

    def as_dict(self) -> dict:
        return asdict(self)


def projection_level(page: dict, projection: dict | None,
                     last_latch_event: dict | None = None) -> str:
    """投影水位：把「状态、脏位、世代、戳龄」四路对齐情况压成一个可对敲的水位。"""
    if projection is None:
        return LEVEL_MISSING
    bits: list[str] = []
    if projection.get("latch_state") != page.get("latch_state"):
        bits.append(LEVEL_STATE)
    if projection.get("dirty"):
        bits.append(LEVEL_DIRTY)
    if projection.get("generation") != page.get("feed_generation"):
        bits.append(LEVEL_GENERATION)
    # 页灯回写/手改闩后投影戳未刷新：戳早于末笔闩事件即视为过期
    if (
        last_latch_event
        and projection.get("updated_at")
        and last_latch_event.get("at")
        and str(projection["updated_at"]) < str(last_latch_event["at"])
    ):
        bits.append(LEVEL_STALE)
    return "+".join(bits) if bits else LEVEL_ALIGNED


def _evidence(
    page: dict,
    projection: dict | None,
    open_gaps: list[dict] | None,
    last_write: dict | None,
    window: dict | None,
    last_latch_event: dict | None = None,
) -> dict:
    level = projection_level(page, projection, last_latch_event)
    gap_ids = [g.get("id") for g in (open_gaps or [])]
    return {
        "page_latch": page.get("latch_state"),
        "page_generation": page.get("feed_generation"),
        "projection_latch": (projection or {}).get("latch_state"),
        "projection_dirty": bool((projection or {}).get("dirty")),
        "projection_version": (projection or {}).get("version"),
        "projection_generation": (projection or {}).get("generation"),
        "projection_updated_at": (projection or {}).get("updated_at"),
        "water_level": level,
        "open_gaps": gap_ids,
        "last_write_code": (last_write or {}).get("code"),
        "last_write_result": (last_write or {}).get("result"),
        "window_open": bool(window and window.get("status") == "开窗"),
        "window_forbid": bool(window and window.get("status") == "开窗" and window.get("forbid_write")),
        "last_latch_event": (last_latch_event or {}).get("action"),
        "last_latch_event_at": (last_latch_event or {}).get("at"),
    }


def decide_green_arm_a(
    page: dict,
    projection: dict | None,
    open_gaps: list[dict] | None = None,
    last_write: dict | None = None,
    window: dict | None = None,
    last_latch_event: dict | None = None,
) -> GreenDecision:
    """收口臂 A（运行时唯一）：同屏可核，页灯优先，页仍开闩就把投影齐绿退回。"""
    open_gaps = open_gaps or []
    ev = _evidence(page, projection, open_gaps, last_write, window, last_latch_event)
    level = ev["water_level"]
    page_tripped = page.get("latch_state") == TRIPPED
    proj_tripped = (projection or {}).get("latch_state") == TRIPPED
    gap_open = bool(open_gaps)

    basis = (
        f"页灯={ev['page_latch']} g{ev['page_generation']}；"
        f"投影水位={level}（{ev['projection_latch']} v{ev['projection_version']} "
        f"{'脏' if ev['projection_dirty'] else '净'}）；"
        f"写口回执={ev['last_write_code'] or '无'}；"
        f"开窗旁读={'禁写' if ev['window_forbid'] else '无禁写'}；"
        f"未结缺口={ev['open_gaps'] or '无'}"
    )

    if not page_tripped:
        # 页灯开闩：无论投影是否曾被刷绿，齐绿一律不算数。
        if proj_tripped:
            return GreenDecision(
                arm="A", green=False, claim=False, frozen=True,
                gap_required=True, gap_open=gap_open, code=GREEN_RETRACTED,
                basis=basis,
                detail="页灯仍开闩，投影齐绿退回；写口按页灯放行，恢复钮按页灯拒开，缺口必须可核",
                evidence=ev,
            )
        if level != LEVEL_ALIGNED:
            return GreenDecision(
                arm="A", green=False, claim=False, frozen=True,
                gap_required=True, gap_open=gap_open, code=GREEN_FROZEN,
                basis=basis,
                detail="页灯开闩且投影水位拧花，冻结任何成功色；先纠偏收束水位",
                evidence=ev,
            )
        return GreenDecision(
            arm="A", green=False, claim=False, frozen=False,
            gap_required=False, gap_open=gap_open, code=GREEN_GRAY,
            basis=basis,
            detail="页灯开闩且投影未齐，不存在齐绿宣称",
            evidence=ev,
        )

    if not proj_tripped:
        return GreenDecision(
            arm="A", green=False, claim=False, frozen=True,
            gap_required=True, gap_open=gap_open, code=GREEN_GRAY,
            basis=basis,
            detail="页灯已扳但投影水位未齐（页完好投影灰），齐绿不成立，挂缺口待纠偏",
            evidence=ev,
        )

    if level != LEVEL_ALIGNED:
        return GreenDecision(
            arm="A", green=False, claim=False, frozen=True,
            gap_required=True, gap_open=gap_open, code=GREEN_FROZEN,
            basis=basis,
            detail="投影水位拧花（半截脏/世代错位/戳过期），冻结齐绿宣称，待纠偏收束",
            evidence=ev,
        )

    if gap_open:
        return GreenDecision(
            arm="A", green=False, claim=False, frozen=True,
            gap_required=True, gap_open=True, code=GREEN_FROZEN,
            basis=basis,
            detail="闩对齐缺口未结清，冻结齐绿宣称；缺口关闭前不得按投影假齐绿拒写",
            evidence=ev,
        )

    return GreenDecision(
        arm="A", green=True, claim=True, frozen=False,
        gap_required=False, gap_open=False, code=GREEN_OK,
        basis=basis,
        detail="页灯、投影水位、写口回执、开窗旁读同屏一致，齐绿可由证据重放",
        evidence=ev,
    )


def decide_green_arm_b(
    page: dict,
    projection: dict | None,
    open_gaps: list[dict] | None = None,
    last_write: dict | None = None,
    window: dict | None = None,
    last_latch_event: dict | None = None,
) -> GreenDecision:
    """对照臂 B：以缺口账为准。投影色块可先绿，缺口未结清前宣称冻结。"""
    open_gaps = open_gaps or []
    ev = _evidence(page, projection, open_gaps, last_write, window, last_latch_event)
    level = ev["water_level"]
    proj_tripped = (projection or {}).get("latch_state") == TRIPPED
    proj_dirty = bool((projection or {}).get("dirty"))
    gap_open = bool(open_gaps)
    gap_required = level != LEVEL_ALIGNED

    basis = (
        f"投影戳={ev['projection_latch']} v{ev['projection_version']} "
        f"updated_at={ev['projection_updated_at']}；投影水位={level}；"
        f"页灯={ev['page_latch']}；缺口={'开' if gap_open else ('必须钉但未钉' if gap_required else '无')}"
    )

    # 臂 B 允许投影色块先绿（含半截脏水位：色块可亮，但宣称冻结）。
    color_green = bool(proj_tripped)

    if not color_green:
        return GreenDecision(
            arm="B", green=False, claim=False, frozen=gap_required,
            gap_required=gap_required, gap_open=gap_open, code=GREEN_GRAY,
            basis=basis,
            detail="投影色块未绿，缺口账不构成齐绿成功",
            evidence=ev,
        )

    if proj_dirty:
        return GreenDecision(
            arm="B", green=True, claim=False, frozen=True,
            gap_required=True, gap_open=gap_open, code=GREEN_FROZEN,
            basis=basis,
            detail="投影色块保绿但水位半截脏，必须钉闩对齐缺口并冻结齐绿宣称",
            evidence=ev,
        )

    if gap_required:
        return GreenDecision(
            arm="B", green=True, claim=False, frozen=True,
            gap_required=True, gap_open=gap_open, code=GREEN_FROZEN,
            basis=basis,
            detail=(
                "投影色块可先绿；页灯开闩或水位拧花，必须钉闩对齐缺口并冻结齐绿宣称"
                if not gap_open else
                "闩对齐缺口未结清，投影色块保绿但齐绿宣称冻结"
            ),
            evidence=ev,
        )

    return GreenDecision(
        arm="B", green=True, claim=True, frozen=False,
        gap_required=False, gap_open=False, code=GREEN_OK,
        basis=basis,
        detail="缺口账结清，投影色块绿且宣称可算成功",
        evidence=ev,
    )


def evaluate(
    page: dict,
    projection: dict | None,
    open_gaps: list[dict] | None = None,
    last_write: dict | None = None,
    window: dict | None = None,
    last_latch_event: dict | None = None,
) -> dict:
    """同屏产出两臂结论；运行时只采用臂 A。"""
    a = decide_green_arm_a(page, projection, open_gaps, last_write, window, last_latch_event)
    b = decide_green_arm_b(page, projection, open_gaps, last_write, window, last_latch_event)
    return {
        "runtime_arm": RUNTIME_GREEN_ARM,
        "runtime_arm_name": GREEN_ARM_NAME[RUNTIME_GREEN_ARM],
        "runtime": a.as_dict(),
        "arm_a": a.as_dict(),
        "arm_b": b.as_dict(),
        "diverged": a.green != b.green or a.claim != b.claim,
        "opposite": a.green != b.green,
        "evidence": a.evidence,
    }


def gather_evidence(conn, board_id: int) -> dict:
    """从整库同一快照收齐同屏可核证据；板不存在返回空 dict。"""
    page_row = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    if page_row is None:
        return {}
    page = dict(page_row)
    proj_row = conn.execute(
        "SELECT * FROM latch_projection WHERE board_id=?", (board_id,)
    ).fetchone()
    projection = dict(proj_row) if proj_row else None
    open_gaps = [dict(r) for r in conn.execute(
        "SELECT * FROM projection_gaps WHERE board_id=? AND status='待核' ORDER BY id",
        (board_id,),
    ).fetchall()]
    write_row = conn.execute(
        "SELECT * FROM write_attempts WHERE board_id=? ORDER BY id DESC LIMIT 1",
        (board_id,),
    ).fetchone()
    last_write = dict(write_row) if write_row else None
    win_row = conn.execute(
        "SELECT * FROM reset_windows WHERE board_id=? AND status='开窗' ORDER BY id DESC LIMIT 1",
        (board_id,),
    ).fetchone()
    window = dict(win_row) if win_row else None
    latch_row = conn.execute(
        "SELECT * FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 1",
        (board_id,),
    ).fetchone()
    last_latch_event = dict(latch_row) if latch_row else None
    return {
        "page": page,
        "projection": projection,
        "open_gaps": open_gaps,
        "last_write": last_write,
        "window": window,
        "last_latch_event": last_latch_event,
    }


def evaluate_board(conn, board_id: int) -> dict:
    """在给定连接/事务快照上评估齐绿；板不存在返回 {}。"""
    ev = gather_evidence(conn, board_id)
    if not ev:
        return {}
    return evaluate(
        ev["page"],
        ev["projection"],
        ev["open_gaps"],
        ev["last_write"],
        ev["window"],
        ev["last_latch_event"],
    )
