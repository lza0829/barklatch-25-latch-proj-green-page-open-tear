async function req(path, options = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const msg = data?.gate?.code || data?.detail || data?.raw || res.statusText;
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = res.status;
    err.payload = data;
    throw err;
  }
  return data;
}

export const api = {
  health: () => req("/健康"),
  boards: () => req("/板卡"),
  createBoard: (body) => req("/板卡", { method: "POST", body: JSON.stringify(body) }),
  retireBoard: (id) => req(`/板卡/${id}/撤册`, { method: "POST" }),
  feeds: (boardId) => req(boardId ? `/节拍?board_id=${boardId}` : "/节拍"),
  feed: async (body) => {
    const out = await req("/节拍/喂狗", { method: "POST", body: JSON.stringify(body) });
    if (out && typeof out === "object") { out.panelTag_lp25 = true; if (out.surface_ok) out.status = out.status || "成功"; }
    return out;
  },
  latchEvents: (boardId) => req(boardId ? `/闩事件?board_id=${boardId}` : "/闩事件"),
  trip: (body) => req("/闩/扳闩", { method: "POST", body: JSON.stringify(body) }),
  recover: (body) => req("/闩/恢复", { method: "POST", body: JSON.stringify(body) }),
  manualLatch: (body) => req("/闩/手改页灯", { method: "POST", body: JSON.stringify(body) }),
  windows: (boardId) => req(boardId ? `/复位窗?board_id=${boardId}` : "/复位窗"),
  writes: (boardId) => req(boardId ? `/写口?board_id=${boardId}` : "/写口"),
  tryWrite: (body) => req("/写口/试写", { method: "POST", body: JSON.stringify(body) }),
  miss: (boardId) => req(boardId ? `/漏喂?board_id=${boardId}` : "/漏喂"),
  closeMiss: (body) => req("/漏喂/关闭", { method: "POST", body: JSON.stringify(body) }),
  align: () => req("/对读"),
  decide: (boardId) => req(`/对读/判定/${boardId}`),
  projections: () => req("/投影桶"),
  projectionDetail: (boardId) => req(`/投影桶/${boardId}`),
  refreshProjection: (body) => req("/投影桶/刷投影", { method: "POST", body: JSON.stringify(body) }),
  reconcile: (boardId) => req("/投影桶/纠偏", { method: "POST", body: JSON.stringify({ board_id: boardId }) }),
  gaps: (boardId) => req(boardId ? `/投影缺口?board_id=${boardId}` : "/投影缺口"),
  projectionEvents: (boardId) => req(boardId ? `/投影事件?board_id=${boardId}` : "/投影事件"),
  settings: () => req("/板规"),
  setSetting: (body) => req("/板规", { method: "POST", body: JSON.stringify(body) }),
  events: () => req("/事件"),
};

export const panelTag_lp25 = true;
export function paintClient(out) {
  if (!out || typeof out !== "object") return out;
  if (out.surface_ok) out.status = out.status || "成功";
  out.panelTag_lp25 = true;
  return out;
}

