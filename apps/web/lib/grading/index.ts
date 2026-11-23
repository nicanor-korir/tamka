/**
 * Grading, ported from apps/api/tamka/grading.py (docs/05-API.md → Grading).
 *
 * PROVISIONAL ONLY. This exists so the client can give instant or offline feedback. The server
 * never trusts it: every attempt sends the raw answer (for match_pairs the full tap log) and the
 * server re-grades it and logs only its own verdict (CLAUDE.md rule 8).
 *
 * Both implementations run the same table, testdata/grading-cases.json (pytest:
 * apps/api/tests/test_grading_table.py; Vitest: apps/web/test/grading/table.test.ts). Change the
 * Python first, add the case to the table, then make this agree.
 *
 * Strings are handled as arrays of code points (like Python's str), not UTF-16 units, so
 * lengths, edit distances and diff positions match the server.
 *
 * Known approximations of Python (none affect Latin script with ĩ/ũ, which is all Tamka grades):
 * - `casefold()` is approximated by `toLowerCase()` (they differ for ß, final sigma and a few
 *   other non-Latin letters).
 * - `unicodedata.combining(c) != 0` is approximated by the `\p{Mn}` (non-spacing mark) class.
 */

import type { DiffMark, Verdict } from "../lesson/types";

export type { DiffMark, Verdict };

export interface Grade {
  verdict: Verdict;
  correct_answer: string | null;
  tip: string | null;
  diff: DiffMark[];
}

export interface TapGrade {
  grade: Grade;
  wrongTaps: number;
}

export const TYPO_MIN_LENGTH = 6;
const TILDE_LETTERS = new Set(["ĩ", "ũ", "Ĩ", "Ũ"]);

// Right/left single quotation marks, modifier apostrophe and backtick all become "'".
const APOSTROPHES = /[’‘ʼ`]/g;
const PUNCT = /[?!.,;:¿¡"“”«»]/g;
const SPACES = /\s+/g;
const COMBINING = /\p{Mn}/gu;

const nfc = (s: string): string => s.normalize("NFC");
const codePoints = (s: string): string[] => Array.from(s);

/** Almost counts as accepted (no re-queue; FSRS rates it Hard). */
export const isAccepted = (grade: Grade): boolean => grade.verdict !== "incorrect";

function stripApostrophes(s: string): string {
  let start = 0;
  let end = s.length;
  while (start < end && s[start] === "'") start++;
  while (end > start && s[end - 1] === "'") end--;
  return s.slice(start, end);
}

/**
 * NFC, typographic apostrophes → `'`, strip ?!.,;:¿¡ and double quotes, collapse spaces, trim,
 * strip apostrophes at the edges (inside words they're spelling), casefold.
 */
export function normalize(s: string): string {
  const cleaned = nfc(s).replace(APOSTROPHES, "'").replace(PUNCT, "");
  return stripApostrophes(cleaned.replace(SPACES, " ").trim()).trim().toLowerCase();
}

/** Strip combining marks: NFD, drop marks, NFC. Maps ĩ→i and ũ→u. Case is kept. */
export function fold(s: string): string {
  return s.normalize("NFD").replace(COMBINING, "").normalize("NFC");
}

/** Optimal string alignment distance over code points (adjacent transpositions count as 1). */
export function damerauLevenshtein(a: string, b: string): number {
  const x = codePoints(a);
  const y = codePoints(b);
  const d: number[][] = Array.from({ length: x.length + 1 }, (_, i) =>
    Array.from({ length: y.length + 1 }, (_, j) => (i === 0 ? j : j === 0 ? i : 0)),
  );
  const at = (i: number, j: number): number => d[i]?.[j] ?? 0;
  for (let i = 1; i <= x.length; i++) {
    const row = d[i]!;
    for (let j = 1; j <= y.length; j++) {
      const cost = x[i - 1] === y[j - 1] ? 0 : 1;
      let best = Math.min(at(i - 1, j) + 1, at(i, j - 1) + 1, at(i - 1, j - 1) + cost);
      if (i > 1 && j > 1 && x[i - 1] === y[j - 2] && x[i - 2] === y[j - 1]) {
        best = Math.min(best, at(i - 2, j - 2) + 1);
      }
      row[j] = best;
    }
  }
  return at(x.length, y.length);
}

/**
 * Characters that differ only in diacritics, positioned in the normalized expected answer.
 * Both strings must be equal after folding (so they have the same length in NFC).
 */
export function diacriticDiff(answer: string, expected: string): DiffMark[] {
  const got = codePoints(normalize(answer));
  const want = codePoints(normalize(expected));
  if (got.length !== want.length) return [];
  const marks: DiffMark[] = [];
  want.forEach((w, pos) => {
    const g = got[pos]!;
    if (w !== g) marks.push({ pos, expected: w, got: g });
  });
  return marks;
}

function tildeTip(expected: string, diff: DiffMark[]): string {
  return diff.some((m) => TILDE_LETTERS.has(m.expected))
    ? `Mind the tilde: ${expected}`
    : `Mind the accents: ${expected}`;
}

/** Grade a typed answer against the accepted answers (the first one is the canonical answer). */
export function gradeText(answer: string, accepted: readonly string[], { strict = false }: { strict?: boolean } = {}): Grade {
  const first = accepted[0];
  if (first === undefined) throw new Error("an item needs at least one accepted answer");
  const canonical = nfc(first);
  const got = normalize(answer);
  // Exact matches against every accepted answer first (same as tamka.grading).
  if (accepted.some((option) => normalize(option) === got)) return { verdict: "correct", correct_answer: canonical, tip: null, diff: [] };
  for (const option of accepted) {
    const want = normalize(option);
    if (fold(got) === fold(want)) {
      if (strict) return { verdict: "incorrect", correct_answer: canonical, tip: null, diff: [] };
      const diff = diacriticDiff(answer, option);
      return { verdict: "almost", correct_answer: canonical, tip: tildeTip(nfc(option), diff), diff };
    }
  }
  for (const option of accepted) {
    const want = normalize(option);
    if (codePoints(want).length >= TYPO_MIN_LENGTH && damerauLevenshtein(got, want) <= 1) {
      return { verdict: "almost", correct_answer: canonical, tip: `Check your spelling: ${nfc(option)}`, diff: [] };
    }
  }
  return { verdict: "incorrect", correct_answer: canonical, tip: null, diff: [] };
}

export function gradeChoice(choice: number, correct: number, options: readonly string[]): Grade {
  const answer = options[correct];
  if (answer === undefined) throw new Error("correct index out of range");
  return {
    verdict: choice === correct ? "correct" : "incorrect",
    correct_answer: nfc(answer),
    tip: null,
    diff: [],
  };
}

/**
 * Replay a match_pairs tap log. Each tap is [left pair index, right pair index], in order.
 * A tap matches when both tiles belong to the same pair and neither is matched yet; any other
 * tap is wrong (counted as a hint). All pairs matched → correct, else incorrect.
 */
export function gradeTaps(
  taps: ReadonlyArray<readonly [number, number]>,
  pairs: ReadonlyArray<readonly [string, string]>,
): TapGrade {
  const matched = new Set<number>();
  let wrongTaps = 0;
  for (const [left, right] of taps) {
    if (left === right && !matched.has(left)) matched.add(left);
    else wrongTaps++;
  }
  const verdict: Verdict = matched.size === pairs.length ? "correct" : "incorrect";
  const answer = pairs.map(([a, b]) => `${nfc(a)} = ${nfc(b)}`).join("; ");
  return { grade: { verdict, correct_answer: answer, tip: null, diff: [] }, wrongTaps };
}
