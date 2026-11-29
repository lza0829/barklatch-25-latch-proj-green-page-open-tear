import React, { useEffect, useState } from "react";
import { api } from "../api";
import { CodeChip, GreenTag, Panel } from "../components";

const CODE_NOTE = {
  WRITE_ALLOWED: "页灯开闩放行（臂A；投影即使已扳也不拒）",
  PAGE_LATCH_TRIPPED: "页灯已扳拒写（与投影无关）",
  RESET_WINDOW_FORBID: "复位窗开窗禁写（优先于已扳判定）",
};

export default function Writes() {
  const [boards, setBoards] = useState([]);
  const [rows, setRows] = useState([]);
  const [windows, setWindows] = useState([]);
  const [boardId, setBoardId] = useState(1);
  const [payload, setPayload] = useState("cfg=1");
  const [reconcile, setReconcile] = useState(true);
  const [receipt, setReceipt] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [b, w, win] = await Promise.all([api.boards(), api.writes(), api.windows()]);
      setBoards(b); setRows(w); setWindows(win);
    } catch (e) { setErr(String(e.message || e)); }
  };

  useEffect(() => { load(); }, []);

  const openWin = windows.find((w) => w.board_id === Number(boardId) && w.status === "开窗");

  const tryWrite = async () => {
    setErr(""); setMsg(""); setReceipt(null);
    try {
      const r = await api.tryWrite({ board_id: Number(boardId), payload, reconcile });
      setReceipt(r);
      setMsg("写成");
      await load();
    } catch (e) {
      // 409 也带结构化回执（拒写已落库）
      setReceipt(e.payload);
      setErr(`拒写：${e.payload?.gate?.code || e.message}`);
      await load();
    }
  };

  return (
    <div className="page">
      <h1>业务写口</h1>
      <p className="sub">闸口固定臂A、只听页灯。投影已扳而页灯开闩时一律放行；拒写留可区分回执码并落库。</p>
      <Panel title="写口试写">
        <div className="row">
          <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
            {boards.map((b) => <option key={b.id} value={b.id}>#{b.id} {b.name} · 页灯{b.latch_state}</option>)}
          </select>
          <input value={payload} onChange={(e) => setPayload(e.target.value)} style={{ minWidth: 180 }} />
          <label className="check"><input type="checkbox" checked={reconcile} onChange={(e) => setReconcile(e.target.checked)} /> 写前自动纠偏</label>
          <button onClick={tryWrite}>试写</button>
          <button className="ghost" onClick={load}>刷新</button>
        </div>
        {/* 开窗旁读条 */}
        <div className="side-read">
          开窗旁读：{openWin
            ? <span className="tag tripped">开窗禁写中（forbid_write={openWin.forbid_write}）关窗 {openWin.closes_at}</span>
            : <span className="tag open">无开窗</span>}
        </div>
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
        {/* 写口回执条 */}
        {receipt?.gate && (
          <div className="receipt">
            <CodeChip code={receipt.gate.code} />
            <span className="hint">{CODE_NOTE[receipt.gate.code] || receipt.gate.detail}</span>
            <span className="basis">{receipt.gate.basis}</span>
            {receipt.green && <GreenTag green={receipt.green} />}
            {receipt.green?.runtime?.gap_open && (
              <span className="tag tripped">齐绿缺口未结清：拒写条须跟缺口，不得按投影假齐绿</span>
            )}
            {receipt.reconcile?.changed && <span className="tag open">写前已纠偏（缺口{receipt.reconcile.closed_gaps?.join(",") || "无"}收口）</span>}
          </div>
        )}
      </Panel>
      <Panel title="写口留痕（含拒写码）">
        <table>
          <thead><tr><th>ID</th><th>板</th><th>载荷</th><th>结果</th><th>拒写码</th><th>备注</th><th>时间</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.id}</td><td className="mono">{r.board_id}</td><td className="mono">{r.payload}</td>
                <td>{r.result}</td><td>{r.code ? <CodeChip code={r.code} /> : "-"}</td><td>{r.note}</td><td className="mono">{r.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </div>
  );
}
