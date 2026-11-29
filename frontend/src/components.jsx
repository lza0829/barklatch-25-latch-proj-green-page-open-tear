import React from "react";

export const OPEN = "开闩";
export const TRIPPED = "已扳闩";

export function ArmBadge({ arm, name }) {
  // 固定臂徽标：只展示当前落臂，绝不提供切换（界面不弹选型）
  return (
    <span className="arm-badge" title={`运行时唯一权威臂：${name}`}>
      权威臂 {arm} · {name}
    </span>
  );
}

export function LatchTag({ state, muted }) {
  return (
    <span className={`tag ${state === OPEN ? "open" : "tripped"} ${muted ? "dim" : ""}`}>
      {state}
    </span>
  );
}

export function GapTag({ status }) {
  return <span className={`tag gap ${status === "待核" ? "tripped" : "open"}`}>{status}</span>;
}

export function CodeChip({ code }) {
  const cls =
    code === "WRITE_ALLOWED" || code === "RECOVER_ALLOWED"
      ? "code-ok"
      : code === "RESET_WINDOW_FORBID"
      ? "code-warn"
      : "code-deny";
  return <span className={`code-chip ${cls}`}>{code}</span>;
}

export function Panel({ title, extra, children }) {
  return (
    <div className="panel">
      <div className="panel-head">
        <h3>{title}</h3>
        {extra ? <div className="panel-extra">{extra}</div> : null}
      </div>
      {children}
    </div>
  );
}
