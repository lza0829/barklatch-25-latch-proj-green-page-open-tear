import React, { useEffect, useState } from "react";
import { api } from "../api";
import { ArmBadge, LatchTag, CodeChip, GreenTag, WaterLevel, TRIPPED } from "../components";

export default function Latch() {
  const [boards, setBoards] = useState([]);
  const [events, setEvents] = useState([]);
  const [projections, setProjections] = useState([]);
  const [green, setGreen] = useState(null);
  const [boardId, setBoardId] = useState(1);
  const [injectFault, setInjectFault] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [b, e, p] = await Promise.all([api.boards(), api.latchEvents(), api.projections()]);
      setBoards(b); setEvents(e); setProjections(p);
      if (b.length && !b.some((x) => x.id === boardId)) setBoardId(b[0].id);
      const id = b.some((x) => x.id === Number(boardId)) ? Number(boardId) : b[0]?.id;
      if (id != null) setGreen(await api.green(id));
    } catch (e) { setErr(String(e.message || e)); }
  };

  useEffect(() => { load(); }, []);

  const current = boards.find((b) => b.id === Number(boardId));
  const proj = projections.find((p) => p.board_id === Number(boardId));
  // 恢复钮只认页灯（臂A）：装饰性可用性同时挂齐绿证据/水位，避免「投影已扳就偷放开」。
  const recoverDisabled = !current || current.latch_state !== TRIPPED;
  const greenRt = green?.runtime;
  const recoverReason = recoverDisabled
    ? "页灯未扳：臂A下恢复外写不可用（投影已扳不构成条件）"
    : greenRt?.frozen
    ? "页灯已扳但齐绿水位冻结/缺口未结清：可恢复，但需旁读缺口"
    : "页灯已扳，可恢复";

  const trip = async () => {
    setErr(""); setMsg("");
    try {
      await api.trip({ board_id: Number(boardId), reason: "超时未喂", fault: injectFault ? "物化失败" : null });
      setMsg(injectFault ? "已注入物化失败：整笔应回滚改前" : "已扳闩、开窗并同事务物化投影");
      await load();
    } catch (e) { setErr(`${e.message}（HTTP ${e.status}）`); await load(); }
  };

  const recover = async () => {
    setErr(""); setMsg("");
    try {
      const r = await api.recover({ board_id: Number(boardId), reason: "人工恢复" });
      setMsg(`已恢复，世代+1，闸口=${r.gate?.code || ""}`);
      await load();
    } catch (e) {
      const code = e.payload?.gate?.code || e.message;
      setErr(`恢复外写拒开：${code}（页灯未扳，投影已扳不算数）`);
      await load();
    }
  };

  return (
    <div className="page">
      <h1>复位闩</h1>
      <p className="sub">扳闩/恢复的闩态改写与投影物化同笔成败；恢复外写闸固定臂A、只听页灯。故障注入可验证整笔回滚。</p>
      <div className="panel">
        <ArmBadge arm="A" name="以板卡册闩态灯为准" />
        <div className="row" style={{ marginTop: 12 }}>
          <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
            {boards.map((b) => (
              <option key={b.id} value={b.id}>#{b.id} {b.name} · 页灯{b.latch_state}</option>
            ))}
          </select>
          <button className="danger" onClick={trip}>扳闩</button>
          <button onClick={recover} disabled={recoverDisabled}
            title={recoverReason}>
            恢复开闩
          </button>
          <label className="check"><input type="checkbox" checked={injectFault} onChange={(e) => setInjectFault(e.target.checked)} /> 注入物化失败（脏回滚）</label>
          <button className="ghost" onClick={load}>刷新</button>
        </div>
        {current && (
          <div className="state-strip">
            <span>页灯（权威）：<LatchTag state={current.latch_state} /></span>
            <span>投影桶：{proj ? <LatchTag state={proj.latch_state} muted={proj.latch_state !== current.latch_state} /> : "-"}</span>
            <span>投影水位：<WaterLevel level={greenRt?.evidence?.water_level} /></span>
            <span>齐绿：<GreenTag green={green} /></span>
            <span className="mono hint">投影 v{proj?.version ?? "-"} {proj?.dirty ? "· 脏" : "· 净"}</span>
            {recoverDisabled && <CodeChip code="PAGE_NOT_TRIPPED" />}
          </div>
        )}
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
      </div>
      <div className="panel">
        <table>
          <thead><tr><th>ID</th><th>板</th><th>动作</th><th>世代</th><th>详情</th><th>时间</th></tr></thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id}><td className="mono">{e.id}</td><td className="mono">{e.board_id}</td><td>{e.action}</td>
                <td className="mono">{e.generation}</td><td>{e.detail}</td><td className="mono">{e.at}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
