/**
 * Geometry and words for the "Why now?" forgetting-curve chart (M4-03). Pure: the SVG component
 * draws what this returns. Data: GET /lexemes/{id}/memory (curve from the last review to past the
 * due date, past reviews, due, target).
 */
import type { LexemeMemory } from "./types";

export const CHART = { width: 560, height: 240, left: 44, right: 540, top: 20, bottom: 196 } as const;

export interface ChartPoint {
  x: number;
  y: number;
}

export interface ChartTick {
  x: number;
  label: string;
  anchor: "start" | "middle" | "end";
  now?: boolean;
}

export interface ChartModel {
  /** The curve up to now (solid) and after now (dashed: a forecast). */
  past: string;
  future: string;
  /** The desired-retention line. */
  targetY: number;
  targetLabel: string;
  /** Top and bottom of the y axis, as labels. */
  yMax: string;
  yMin: string;
  reviews: Array<ChartPoint & { at: string }>;
  due: ChartPoint;
  now: ChartPoint | null;
  ticks: ChartTick[];
}

const DAY = 86_400_000;
const ms = (iso: string): number => new Date(iso).getTime();

/** R at time t, linear between curve points (clamped to the ends). */
export function recallAt(curve: LexemeMemory["curve"], t: number): number {
  if (curve.length === 0) return 0;
  const first = curve[0]!;
  if (t <= ms(first.t)) return first.r;
  for (let i = 1; i < curve.length; i++) {
    const a = curve[i - 1]!;
    const b = curve[i]!;
    const ta = ms(a.t);
    const tb = ms(b.t);
    if (t <= tb) return tb === ta ? b.r : a.r + ((b.r - a.r) * (t - ta)) / (tb - ta);
  }
  return curve[curve.length - 1]!.r;
}

export function formatDay(iso: string | number, timeZone?: string): string {
  const d = new Date(iso);
  try {
    return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone }).format(d);
  } catch {
    return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }).format(d);
  }
}

const round1 = (n: number): number => Math.round(n * 10) / 10;

export function buildChart(memory: LexemeMemory, now: Date, timeZone?: string): ChartModel {
  const { left, right, top, bottom } = CHART;
  const nowMs = now.getTime();
  const curve = memory.curve;
  const times = [...curve.map((p) => ms(p.t)), ...memory.reviews.map((r) => ms(r.at)), ms(memory.due), nowMs];
  const t0 = Math.min(...times);
  const t1 = Math.max(...times);
  const span = Math.max(t1 - t0, 1);
  const rs = [...curve.map((p) => p.r), memory.target];
  // Zoom the y axis onto the part that matters: from 100% down to just under the lowest point.
  const lo = Math.min(0.5, Math.floor((Math.min(...rs) - 0.05) * 10) / 10);
  const yLo = Math.max(0, lo);
  const x = (t: number): number => round1(left + ((t - t0) / span) * (right - left));
  const y = (r: number): number => round1(top + ((1 - r) / (1 - yLo || 1)) * (bottom - top));

  const pts = curve.map((p) => ({ t: ms(p.t), r: p.r }));
  const before = pts.filter((p) => p.t <= nowMs);
  const after = pts.filter((p) => p.t > nowMs);
  const atNow = pts.length && nowMs >= pts[0]!.t && nowMs <= pts[pts.length - 1]!.t ? [{ t: nowMs, r: recallAt(curve, nowMs) }] : [];
  const line = (list: Array<{ t: number; r: number }>): string =>
    list.length < 2 ? "" : list.map((p, i) => `${i === 0 ? "M" : "L"}${x(p.t)} ${y(p.r)}`).join(" ");

  const dueMs = ms(memory.due);
  const nowX = x(nowMs);
  const ticks: ChartTick[] = [];
  const firstAt = memory.reviews[0]?.at ?? curve[0]?.t;
  if (firstAt) ticks.push({ x: x(ms(firstAt)), label: formatDay(firstAt, timeZone), anchor: "start" });
  ticks.push({ x: nowX, label: Math.abs(dueMs - nowMs) < DAY && dueMs <= nowMs ? "Today" : "Now", anchor: "middle", now: true });
  const ahead = Math.round((t1 - nowMs) / DAY);
  if (ahead >= 1) ticks.push({ x: x(t1), label: `+${ahead} ${ahead === 1 ? "day" : "days"}`, anchor: "end" });
  // Keep labels from colliding with "Now".
  const shown = ticks.filter((t) => t.now || Math.abs(t.x - nowX) > 70);

  return {
    past: line([...before, ...atNow]),
    future: line([...atNow, ...after]),
    targetY: y(memory.target),
    targetLabel: `${Math.round(memory.target * 100)}% target`,
    yMax: "100%",
    yMin: `${Math.round(yLo * 100)}%`,
    // Just after a review, recall is 100%: the dots sit on the top line.
    reviews: memory.reviews.map((r) => ({ x: x(ms(r.at)), y: y(1), at: r.at })),
    due: { x: x(dueMs), y: y(recallAt(curve, dueMs)) },
    now: atNow.length ? { x: nowX, y: y(atNow[0]!.r) } : null,
    ticks: shown,
  };
}

/** The text alternative: what the chart says, in a sentence or three. */
export function chartSummary(memory: LexemeMemory, now: Date, timeZone?: string): string {
  const pct = (r: number) => `${Math.round(r * 100)}%`;
  const target = pct(memory.target);
  const dueDay = formatDay(memory.due, timeZone);
  const n = memory.reviews.length;
  const reviewed =
    n === 0 ? "No reviews yet." : `Practised ${n} ${n === 1 ? "time" : "times"}, last on ${formatDay(memory.reviews[n - 1]!.at, timeZone)}.`;
  const when =
    ms(memory.due) <= now.getTime()
      ? `It reached the ${target} target on ${dueDay}, so it's due now.`
      : `It reaches the ${target} target around ${dueDay}, so it's due then.`;
  return `About ${pct(memory.retrievability)} chance you'd recall it now. ${when} ${reviewed}`;
}
