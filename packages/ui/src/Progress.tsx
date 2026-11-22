import type { ReactElement } from "react";
import { Icon } from "./Icon";

export interface ProgressBarProps {
  /** Items done so far. */
  value: number;
  max?: number;
  label?: string;
  className?: string;
}

export function ProgressBar({ value, max = 100, label = "Lesson progress", className }: ProgressBarProps): ReactElement {
  const clamped = Math.min(Math.max(value, 0), max);
  const pct = max > 0 ? (clamped / max) * 100 : 0;
  return (
    <div
      className={className ? `tk-progress ${className}` : "tk-progress"}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={clamped}
    >
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

export interface StatProps {
  kind: "streak" | "xp";
  value: number;
}

/** Streak (days) or XP. Always shows its unit. */
export function Stat({ kind, value }: StatProps): ReactElement {
  return (
    <span className={`tk-stat ${kind}`}>
      <Icon name={kind === "streak" ? "flame" : "star"} />
      {value}
      {kind === "streak" ? " " : null}
      {kind === "streak" ? <span style={{ fontWeight: 400, color: "var(--ink-muted)" }}>day streak</span> : " XP"}
    </span>
  );
}
