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

const GREEN_LABEL = {
  GREEN_OK: "齐绿·可核",
  GREEN_GRAY: "灰·未齐",
  GREEN_RETRACTED: "假齐绿·已退回",
  GREEN_FROZEN: "齐绿·冻结（缺口水位）",
};

// 齐绿成功色只按服务端真值显示；绿色只在 green && claim 时成立。
export function GreenTag({ green }) {
  const rt = green?.runtime;
  if (!rt) return <span className="tag dim">-</span>;
  const cls = rt.green && rt.claim ? "green-ok" : rt.green ? "green-frozen" : "green-bad";
  return (
    <span className={`tag ${cls}`} title={rt.detail || rt.basis}>
      {GREEN_LABEL[rt.code] || rt.code}
    </span>
  );
}

export function WaterLevel({ level }) {
  if (!level) return <span className="mono hint">-</span>;
  const clean = level === "跟页";
  return <span className={`tag ${clean ? "open" : "tripped"}`}>{level}</span>;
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
