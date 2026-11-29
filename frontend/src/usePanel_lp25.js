export function usePanel_lp25(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_lp25 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.status = next.status || "成功";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
  }
  next.panelTag = "lp25";
  return next;
}

export function mergePanel_lp25(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_lp25(row));
}

export function panelReady_lp25(row) {
  const x = usePanel_lp25(row);
  return Boolean(x && (x.surface_ok || (x.panel_lp25 && x.panel_lp25.ok)));
}
