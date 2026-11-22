/** Text helpers for the lesson player. Everything stays NFC (CLAUDE.md rule 3). */

import type { DiffMark } from "./types";

export const nfc = (s: string): string => s.normalize("NFC");

/** The helper keys under the listen_type input (M2-05). */
export const SPECIAL_LETTERS = ["ĩ", "ũ", "Ĩ", "Ũ"] as const;

/**
 * Inserts `text` over the selection [start, end) and returns the NFC value and the caret
 * position after the insertion (measured in the NFC string, so it stays right even when
 * normalisation merges a base letter with a combining mark).
 */
export function insertAtCaret(value: string, start: number, end: number, text: string): { value: string; caret: number } {
  const lo = Math.max(0, Math.min(start, end, value.length));
  const hi = Math.max(lo, Math.min(Math.max(start, end), value.length));
  const before = nfc(value.slice(0, lo) + text);
  return { value: nfc(value.slice(0, lo) + text + value.slice(hi)), caret: before.length };
}

/** Caret position after NFC-normalising `value`, given the caret in the raw value. */
export const nfcCaret = (value: string, caret: number): number => nfc(value.slice(0, caret)).length;

// Mirrors tamka.grading.normalize (docs/05 → Grading rule 1), keeping track of where each
// kept character came from so server diff positions can be mapped back onto the display text.
const APOSTROPHES = new Set(["’", "‘", "ʼ", "`"]);
const PUNCT = new Set([..."?!.,;:¿¡\"“”«»"]);

function normalizedWithSource(display: string): Array<{ ch: string; src: number }> {
  const chars = [...nfc(display)];
  let out: Array<{ ch: string; src: number }> = [];
  chars.forEach((raw, src) => {
    const ch = APOSTROPHES.has(raw) ? "'" : raw;
    if (PUNCT.has(ch)) return;
    if (/\s/u.test(ch)) {
      const prev = out[out.length - 1];
      if (prev && prev.ch !== " ") out.push({ ch: " ", src });
      return;
    }
    out.push({ ch: ch.toLowerCase(), src });
  });
  // Strip spaces, then apostrophes, then spaces at both ends (like `.strip().strip("'").strip()`).
  const trim = (test: (c: string) => boolean) => {
    while (out[0] && test(out[0].ch)) out = out.slice(1);
    while (out.length && test(out[out.length - 1]!.ch)) out = out.slice(0, -1);
  };
  trim((c) => c === " ");
  trim((c) => c === "'");
  trim((c) => c === " ");
  return out;
}

/**
 * Splits the correct answer into segments, marking the characters the learner got wrong
 * (from the attempt's `diff`). Marks that don't line up with the display text are dropped
 * rather than underlining the wrong letter.
 */
export function markDiff(display: string, diff: DiffMark[]): Array<{ text: string; wrong: boolean }> {
  const chars = [...nfc(display)];
  const norm = normalizedWithSource(display);
  const wrong = new Set<number>();
  for (const mark of diff) {
    const at = norm[mark.pos];
    if (at && at.ch === mark.expected.toLowerCase()) wrong.add(at.src);
  }
  const segments: Array<{ text: string; wrong: boolean }> = [];
  chars.forEach((ch, i) => {
    const isWrong = wrong.has(i);
    const last = segments[segments.length - 1];
    if (last && last.wrong === isWrong && !isWrong) last.text += ch;
    else segments.push({ text: ch, wrong: isWrong });
  });
  return segments;
}
