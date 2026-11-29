import React, { useEffect, useState } from "react";
import { api } from "../api";
import { LatchTag, GreenTag, OPEN, TRIPPED } from "../components";

export default function Boards() {
  const [rows, setRows] = useState([]);
  const [greenMap, setGreenMap] = useState({});
  const [name, setName] = useState("新板");
  const [timeoutSec, setTimeoutSec] = useState(8);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const b = await api.boards();
      setRows(b);
      const greens = await Promise.all(b.map((r) => api.green(r.id).catch(() => null)));
      const map = {};
      b.forEach((r, i) => { if (greens[i]) map[r.id] = greens[i]; });
      setGreenMap(map);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => { load(); }, []);

  const create = async () => {
    setErr(""); setMsg("");
    try {
      await api.createBoard({ name, timeout_sec: Number(timeoutSec), note: "" });
      setMsg("已登记");
      await load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  const retire = async (id) => {
    setErr(""); setMsg("");
    try {
      await api.retireBoard(id);
      setMsg(`已撤 #${id}`);
      await load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  // 入口①：从板卡册直接改闩态灯（页灯事实源），不物化投影 → 分歧由对读屏挂缺口/纠偏
  const flipLatch = async (r) => {
    setErr(""); setMsg("");
    const next = r.latch_state === OPEN ? TRIPPED : OPEN;
    try {
      const out = await api.manualLatch({ board_id: r.id, latch_state: next, reason: "板卡册手改闩" });
      setMsg(out.gap ? `#${r.id} 页灯→${next}，已挂页灯缺口待纠偏` : `#${r.id} 页灯→${next}`);
      await load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  return (
    <div className="page">
      <h1>板卡册</h1>
      <p className="sub">页灯闩态列即权威事实源（臂A）。手改闩不物化投影，分歧在对读屏挂缺口可核。撤册有未收口缺口/开窗会硬拒。</p>
      <div className="panel">
        <div className="row">
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="板名" />
          <input type="number" value={timeoutSec} onChange={(e) => setTimeoutSec(e.target.value)} style={{ width: 100 }} />
          <button onClick={create}>登记板卡</button>
          <button className="ghost" onClick={load}>刷新</button>
        </div>
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr><th>ID</th><th>名称</th><th>超时</th><th>闩态灯（页灯·权威）</th><th>投影齐绿</th><th>世代</th><th>最后喂狗</th><th>操作</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.id}</td>
                <td>{r.name}</td>
                <td className="mono">{r.timeout_sec}s</td>
                <td><LatchTag state={r.latch_state} /> <span className="hint">页灯</span></td>
                <td><GreenTag green={greenMap[r.id]} /></td>
                <td className="mono">{r.feed_generation}</td>
                <td className="mono">{r.last_feed_at}</td>
                <td className="row-actions">
                  <button className="ghost" onClick={() => flipLatch(r)}>
                    改闩态灯→{r.latch_state === OPEN ? TRIPPED : OPEN}
                  </button>
                  <button className="ghost" onClick={() => retire(r.id)}>撤册</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
