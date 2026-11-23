import type { ReactElement } from "react";
import { cx } from "./cx";
import { Icon } from "./Icon";

export type SyllableScore = "good" | "close" | "miss";

export interface PronunciationMeterProps {
  /** What was said, e.g. the lexeme text. Used for the group label. */
  text: string;
  lang?: string;
  syllables: Array<{ text: string; score: SyllableScore }>;
}

const SCORE_WORD: Record<SyllableScore, string> = { good: "Clear", close: "Close", miss: "Try again" };

/** v2 (scoring). Static render: one bar and one word per syllable. */
export function PronunciationMeter({ text, lang, syllables }: PronunciationMeterProps): ReactElement {
  return (
    <div className="tk-pron" role="group" aria-label={`Pronunciation of ${text}`}>
      {syllables.map((s, i) => (
        <span key={`${s.text}-${i}`} className={`tk-syl ${s.score}`}>
          <b lang={lang}>{s.text}</b>
          <i aria-hidden="true" />
          <small>{SCORE_WORD[s.score]}</small>
        </span>
      ))}
    </div>
  );
}

export type VoiceOrbState = "ready" | "listening" | "thinking" | "speaking";

const ORB: Record<VoiceOrbState, { label: string; status: string }> = {
  ready: { label: "Start speaking", status: "Ready" },
  listening: { label: "Listening", status: "Listening" },
  thinking: { label: "Tamka is thinking", status: "Thinking" },
  speaking: { label: "Tamka is speaking", status: "Speaking" },
};

export interface VoiceOrbProps {
  state: VoiceOrbState;
  onPress?: () => void;
}

/** v2 (Talk). Motion stops under prefers-reduced-motion; the text label always carries the state. */
export function VoiceOrb({ state, onPress }: VoiceOrbProps): ReactElement {
  const eq = (
    <span className="eq" aria-hidden="true">
      <i />
      <i />
      <i />
      <i />
    </span>
  );
  return (
    <div className="tk-col" style={{ alignItems: "center", padding: 0 }}>
      <button type="button" className={cx("tk-orb", state === "ready" && "is-idle")} aria-label={ORB[state].label} onClick={onPress}>
        {state === "ready" ? <Icon name="mic" /> : null}
        {state === "listening" ? (
          <>
            <span className="ring" aria-hidden="true" />
            <span className="ring r2" aria-hidden="true" />
            <span className="ring r3" aria-hidden="true" />
            {eq}
          </>
        ) : null}
        {state === "thinking" ? (
          <span className="dots" aria-hidden="true">
            <span />
            <span />
            <span />
          </span>
        ) : null}
        {state === "speaking" ? eq : null}
      </button>
      <span className="tk-orb-label" aria-live="polite">
        {ORB[state].status}
      </span>
    </div>
  );
}

export interface WaveformProps {
  /** Animate the bars (a clip is playing). Static under prefers-reduced-motion. */
  playing?: boolean;
  className?: string;
}

/**
 * The logo's three bars as an audio-playing indicator (design pass 2026-11-23). Decorative
 * (`aria-hidden`): pair it with text that says "Playing" for screen readers. CSS-only motion.
 */
export function Waveform({ playing = false, className }: WaveformProps): ReactElement {
  return (
    <span className={cx("tk-wave", playing && "is-playing", className)} aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}
