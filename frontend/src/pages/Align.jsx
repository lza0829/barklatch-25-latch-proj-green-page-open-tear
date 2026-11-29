import React, { useEffect, useState } from "react";
import { api } from "../api";
import { ArmBadge, LatchTag, GapTag, CodeChip, GreenTag, WaterLevel, Panel, OPEN, TRIPPED } from "../components";

export default function Align() {
  const [data, setData] = useState(null);
  const [decision, setDecision] = useState(null);
  const [detail, setDetail] = useState(null);
  const [boardId, setBoardId] = useState(1);
  const [target, setTarget] = useState(TRIPPED);
  const [half, setHalf] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const snap = await api.align();
      setData(snap);
      if (snap.板卡投影?.length) {
        const id = snap.板卡投影.some((b) => b.id === boardId) ? boardId : snap.板卡投影[0].id;
        setBoardId(id);
        setDecision(await api.decide(id));
        setDetail(await api.projectionDetail(id));
      }
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectBoard = async (id) => {
    setBoardId(id);
    setDecision(await api.decide(id));
    setDetail(await api.projectionDetail(id));
  };

  const refreshProj = async () => {
    setErr(""); setMsg("");
    try {
      const r = await api.refreshProjection({
        board_id: boardId, latch_state: target, fault: half ? "半截" : null,
      });
      setMsg(r.dirty ? "半截刷投影完成：投影桶留脏，已挂缺口" : "刷投影完成；若与页灯分歧已挂缺口");
      await load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  const reconcile = async () => {
    setErr(""); setMsg("");
    try {
      const r = await api.reconcile(boardId);
      setMsg(r.result.changed ? "已纠偏：投影回拉跟页，缺口收口" : "投影已与页灯一致，无需纠偏");
      await load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  return (
    <div className="page">
      <h1>对读屏</h1>
      <p className="sub">
        页灯（板卡册闩态）与对读闩投影同屏互证。运行时只按固定权威臂判定，投影可脏可滞后，
        分歧自动挂页灯缺口、可核可纠偏。
      </p>
      <Panel
        title="权威臂（固定，不可切换）"
        extra={<button className="ghost" onClick={load}>刷新对读</button>}
      >
        {data && <ArmBadge arm={data.权威臂} name={data.权威臂名} />}
        <p className="hint">已扳判定、业务写闸、恢复外写闸只听页灯；投影桶状态不参与放行判定。</p>
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
      </Panel>

      {data && (
        <Panel title={`板卡页灯 × 投影桶 × 齐绿 · 待核缺口 ${data.counts?.缺口 ?? 0} 处`}>
          <div className="side-read">
            齐绿臂（固定）：{data.齐绿臂} · {data.齐绿臂名}
            <span className="hint">色块只认服务端同屏证据；页灯开闩时投影齐绿一律退回，不设长期假绿。</span>
          </div>
          <table>
            <thead>
              <tr>
                <th>板</th><th>页灯（权威）</th><th>投影桶</th><th>投影水位</th><th>齐绿判定</th>
                <th>脏位</th><th>版本</th><th>探针</th>
              </tr>
            </thead>
            <tbody>
              {data.投影桶?.map((p) => {
                const green = data.齐绿判定?.[`#${p.board_id}`];
                const rt = green?.runtime;
                const level = rt?.evidence?.water_level;
                const diverged = level && level !== "跟页";
                return (
                  <tr key={p.board_id} className={diverged ? "row-diverged" : ""}>
                    <td className="mono">#{p.board_id}</td>
                    <td><LatchTag state={p.page_latch_state} /></td>
                    <td><LatchTag state={p.latch_state} muted={Boolean(diverged)} /></td>
                    <td><WaterLevel level={level} /></td>
                    <td><GreenTag green={green} /></td>
                    <td className="mono">{p.dirty ? "脏" : "净"}</td>
                    <td className="mono">v{p.version}</td>
                    <td><button className="ghost" onClick={() => selectBoard(p.board_id)}>闩态列探针</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Panel>
      )}

      {data && (
        <Panel title="页灯缺口戳（投影缺口台账）">
          <table>
            <thead><tr><th>ID</th><th>板</th><th>页灯</th><th>投影</th><th>状态</th><th>开立</th><th>收口</th><th>详情</th></tr></thead>
            <tbody>
              {(data.投影缺口 || []).map((g) => (
                <tr key={g.id}>
                  <td className="mono">{g.id}</td>
                  <td className="mono">#{g.board_id}</td>
                  <td><LatchTag state={g.page_latch} /></td>
                  <td><LatchTag state={g.projection_latch} muted /></td>
                  <td><GapTag status={g.status} /></td>
                  <td className="mono">{g.opened_at}</td>
                  <td className="mono">{g.closed_at || "-"}</td>
                  <td>{g.detail}</td>
                </tr>
              ))}
              {!data.投影缺口?.length && <tr><td colSpan="8" className="hint">无缺口</td></tr>}
            </tbody>
          </table>
        </Panel>
      )}

      {decision && (
        <Panel title={`#${boardId} 此刻算不算已扳 · 双臂可重放（运行时只采用臂A）`}>
          <div className="arm-grid">
            <div className="arm-card runtime">
              <div className="arm-title">臂A · 运行时（听页灯）</div>
              <LatchTag state={decision.arm_a.tripped ? TRIPPED : OPEN} />
              <CodeChip code={decision.arm_a.code} />
              <p className="basis">{decision.arm_a.basis}</p>
              <p className="hint">{decision.arm_a.detail}</p>
            </div>
            <div className="arm-card contrast">
              <div className="arm-title">臂B · 对照重放（听投影戳，不进运行时）</div>
              <LatchTag state={decision.arm_b.tripped ? TRIPPED : OPEN} muted />
              <CodeChip code={decision.arm_b.code} />
              <p className="basis">{decision.arm_b.basis}</p>
              <p className="hint">{decision.arm_b.detail}</p>
            </div>
          </div>
          <div className="verdict-line">
            运行时闸口结论：<CodeChip code={decision.runtime_gate.code} />
            {decision.diverged && <span className="tag tripped" style={{ marginLeft: 8 }}>当前分歧中</span>}
            {decision.window_forbid && <span className="tag tripped" style={{ marginLeft: 8 }}>复位窗禁写中</span>}
            <span style={{ marginLeft: 8 }}>齐绿：</span>
            <GreenTag green={decision.green} />
          </div>
        </Panel>
      )}

      {decision?.green && (
        <Panel title={`#${boardId} 投影齐绿是否算已扳成功 · 两臂分开重放（运行时只采用齐绿臂A）`}>
          <div className="arm-grid">
            <div className="arm-card runtime">
              <div className="arm-title">齐绿臂A · 运行时（页灯∪水位∪回执∪旁读同屏可核）</div>
              <GreenTag green={{ runtime: decision.green.arm_a }} />
              <CodeChip code={decision.green.arm_a.code} />
              <p className="basis">{decision.green.arm_a.basis}</p>
              <p className="hint">{decision.green.arm_a.detail}</p>
            </div>
            <div className="arm-card contrast">
              <div className="arm-title">齐绿臂B · 对照（以闩对齐缺口账为准）</div>
              <GreenTag green={{ runtime: decision.green.arm_b }} />
              <CodeChip code={decision.green.arm_b.code} />
              <p className="basis">{decision.green.arm_b.basis}</p>
              <p className="hint">{decision.green.arm_b.detail}</p>
            </div>
          </div>
          <div className="verdict-line">
            {decision.green.diverged
              ? <span className="tag tripped">两臂结论相反：同一「投影齐绿、页开闩」场景，同屏可核臂退回、缺口账臂冻结</span>
              : <span className="tag open">两臂一致</span>}
          </div>
        </Panel>
      )}

      {detail && (
        <Panel title={`#${boardId} 投影桶详情 / 刷投影 / 纠偏（事件痕投影纠偏行）`}>
          <div className="row">
            <select value={boardId} onChange={(e) => selectBoard(Number(e.target.value))}>
              {data?.板卡投影?.map((b) => <option key={b.id} value={b.id}>#{b.id} {b.name}</option>)}
            </select>
            <select value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value={TRIPPED}>刷成 已扳闩</option>
              <option value={OPEN}>刷成 开闩</option>
            </select>
            <label className="check"><input type="checkbox" checked={half} onChange={(e) => setHalf(e.target.checked)} /> 半截（留脏桶）</label>
            <button onClick={refreshProj}>对读屏刷投影</button>
            <button className="danger" onClick={reconcile}>投影纠偏（回拉跟页）</button>
            <button className="ghost" onClick={load}>刷新</button>
          </div>
          <pre className="mono detail-pre">{JSON.stringify(detail.projection, null, 2)}</pre>
          {detail.green && (
            <div className="receipt">
              <span className="hint">齐绿证据同屏：</span>
              <GreenTag green={detail.green} />
              <LatchTag state={detail.green.evidence.page_latch} />
              <WaterLevel level={detail.green.evidence.water_level} />
              <span className="basis">
                写口回执={detail.green.evidence.last_write_code || "无"} ·
                开窗={detail.green.evidence.window_forbid ? "禁写" : "无"} ·
                缺口={detail.green.evidence.open_gaps?.join(",") || "无"}
              </span>
            </div>
          )}
          <table>
            <thead><tr><th>事件</th><th>从</th><th>到</th><th>缺口</th><th>时间</th><th>详情</th></tr></thead>
            <tbody>
              {detail.event_log?.map((l) => (
                <tr key={l.id} className={l.kind.includes("纠偏") ? "row-reconcile" : ""}>
                  <td>{l.kind}</td>
                  <td>{l.from_state || "-"}</td>
                  <td>{l.to_state || "-"}</td>
                  <td className="mono">{l.gap_id ?? "-"}</td>
                  <td className="mono">{l.at}</td>
                  <td>{l.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
    </div>
  );
}
