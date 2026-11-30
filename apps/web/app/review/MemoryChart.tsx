import { CHART, buildChart, chartSummary, formatDay } from "@/lib/review/chart";
import { formatInterval } from "@/lib/review/summary";
import type { LexemeMemory } from "@/lib/review/types";
import styles from "./review.module.css";

export interface MemoryChartProps {
  memory: LexemeMemory;
  /** Server time of the render (keeps server and client markup identical). */
  now: Date;
  timeZone?: string;
  lang?: string;
}

/**
 * The "Why now?" forgetting curve: chance of recall over time, the target line, past reviews and
 * the due point. Inline SVG, tokens only. A `<figure>` whose caption is the text alternative, plus
 * the points as a table for anyone who wants the numbers.
 */
export function MemoryChart({ memory, now, timeZone, lang }: MemoryChartProps) {
  const model = buildChart(memory, now, timeZone);
  const summary = chartSummary(memory, now, timeZone);
  const { left, right, top, bottom, width, height } = CHART;
  const id = `chart-${memory.lexeme.id.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
  const learning = model.mode === "learning";

  return (
    <figure className={styles.figure}>
      <svg className={styles.chart} viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby={`${id}-cap`} focusable="false">
        <line className={styles.gridLine} x1={left} y1={top} x2={right} y2={top} />
        <line className={styles.axis} x1={left} y1={bottom} x2={right} y2={bottom} />
        <text className={styles.yLabel} x={left - 6} y={top + 4} textAnchor="end">
          {model.yMax}
        </text>
        <text className={styles.yLabel} x={left - 6} y={bottom + 4} textAnchor="end">
          {model.yMin}
        </text>
        <line className={styles.target} x1={left} y1={model.targetY} x2={right} y2={model.targetY} />
        <text className={styles.targetLabel} x={left + 6} y={model.targetY - 6}>
          {model.targetLabel}
        </text>
        {model.now ? <line className={styles.nowLine} x1={model.now.x} y1={top} x2={model.now.x} y2={bottom} /> : null}
        {model.past ? <path className={styles.curve} d={model.past} /> : null}
        {model.future ? <path className={styles.forecast} d={model.future} /> : null}
        {model.reviews.map((r, i) => (
          <circle key={`${r.at}-${i}`} className={styles.reviewDot} cx={r.x} cy={r.y} r={6} />
        ))}
        <circle className={styles.dueDot} cx={model.due.x} cy={model.due.y} r={8} />
        {model.ticks.map((t) => (
          <text key={t.label} className={t.now ? styles.tickNow : styles.tick} x={t.x} y={height - 18} textAnchor={t.anchor}>
            {t.label}
          </text>
        ))}
      </svg>

      <ul className={styles.legend} aria-hidden="true">
        <li>
          <span className={styles.keyLine} />
          Chance you&apos;d recall it
        </li>
        {learning ? (
          <li>
            <span className={styles.keyDash} />
            After your next practice
          </li>
        ) : null}
        <li>
          <span className={styles.keyDot} data-tone="leaf" />
          Past reviews
        </li>
        <li>
          <span className={styles.keyDot} data-tone="murram" />
          {learning ? "Next review" : "Due"}
        </li>
      </ul>

      <figcaption id={`${id}-cap`} className={styles.caption}>
        <span className="visually-hidden">
          Forgetting curve for <span lang={lang}>{memory.lexeme.text}</span>.{" "}
        </span>
        {summary}
      </figcaption>

      <details className={styles.data}>
        <summary>Chart data</summary>
        <table>
          <caption className="visually-hidden">
            Chance you&apos;d recall <span lang={lang}>{memory.lexeme.text}</span> over time
          </caption>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Chance you&apos;d recall it</th>
            </tr>
          </thead>
          <tbody>
            {memory.curve.map((p) => (
              <tr key={p.t}>
                <td>{formatDay(p.t, timeZone)}</td>
                <td>{Math.round(p.r * 100)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
        {memory.reviews.length > 0 ? (
          <p>Past reviews: {memory.reviews.map((r) => formatDay(r.at, timeZone)).join(", ")}.</p>
        ) : null}
        <p>Due: {formatDay(memory.due, timeZone)}.</p>
        {memory.forecast ? (
          <>
            <table>
              <caption>After your next practice (predicted)</caption>
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  <th scope="col">Chance you&apos;d recall it</th>
                </tr>
              </thead>
              <tbody>
                {memory.forecast.curve.map((p) => (
                  <tr key={p.t}>
                    <td>{formatDay(p.t, timeZone)}</td>
                    <td>{Math.round(p.r * 100)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p>
              Next review after that practice: in about {formatInterval(memory.forecast.interval_days)} ({formatDay(memory.forecast.due, timeZone)}).
            </p>
          </>
        ) : null}
      </details>
    </figure>
  );
}
