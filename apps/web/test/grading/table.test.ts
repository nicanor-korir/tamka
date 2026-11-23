/**
 * M7-02: the shared grading table (testdata/grading-cases.json) against the TypeScript port.
 * pytest runs the same file against tamka.grading (the reference), so the provisional client
 * verdict can't drift from the server's (CLAUDE.md rule 8).
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  damerauLevenshtein,
  fold,
  gradeChoice,
  gradeTaps,
  gradeText,
  isAccepted,
  normalize,
  type DiffMark,
  type Verdict,
} from "@/lib/grading";

interface Named {
  name: string;
}
interface Table {
  normalize: Array<Named & { input: string; expected: string }>;
  fold: Array<Named & { input: string; expected: string }>;
  damerau_levenshtein: Array<{ a: string; b: string; expected: number }>;
  grade_text: Array<
    Named & {
      answer: string;
      accepted: string[];
      strict: boolean;
      verdict: Verdict;
      correct_answer: string;
      tip: string | null;
      diff: DiffMark[];
    }
  >;
  grade_text_errors: Array<Named & { answer: string; accepted: string[]; error: string }>;
  grade_choice: Array<
    Named & { choice: number; correct: number; options: string[]; verdict: Verdict; correct_answer: string }
  >;
  grade_taps: Array<
    Named & {
      taps: Array<[number, number]>;
      pairs: Array<[string, string]>;
      verdict: Verdict;
      wrong_taps: number;
      correct_answer: string;
    }
  >;
}

const TABLE_PATH = resolve(import.meta.dirname, "../../../../testdata/grading-cases.json");
const raw = readFileSync(TABLE_PATH, "utf8");
const table = JSON.parse(raw) as Table;

describe("shared grading table", () => {
  it("has every section, and its NFD inputs are escaped", () => {
    for (const key of ["normalize", "fold", "damerau_levenshtein", "grade_text", "grade_choice", "grade_taps"] as const) {
      expect(table[key].length, key).toBeGreaterThan(0);
    }
    expect(raw.normalize("NFC")).toBe(raw);
    expect(raw).toContain("\\u0303");
  });

  it.each(table.normalize.map((c) => [c.name, c] as const))("normalize: %s", (_, c) => {
    expect(normalize(c.input)).toBe(c.expected);
  });

  it.each(table.fold.map((c) => [c.name, c] as const))("fold: %s", (_, c) => {
    expect(fold(c.input)).toBe(c.expected);
  });

  it.each(table.damerau_levenshtein.map((c) => [`${c.a} / ${c.b}`, c] as const))("damerauLevenshtein: %s", (_, c) => {
    expect(damerauLevenshtein(c.a, c.b)).toBe(c.expected);
    expect(damerauLevenshtein(c.b, c.a)).toBe(c.expected);
  });

  it.each(table.grade_text.map((c) => [c.name, c] as const))("gradeText: %s", (_, c) => {
    const g = gradeText(c.answer, c.accepted, { strict: c.strict });
    expect(g).toEqual({ verdict: c.verdict, correct_answer: c.correct_answer, tip: c.tip, diff: c.diff });
    expect(isAccepted(g)).toBe(c.verdict === "correct" || c.verdict === "almost");
  });

  it.each(table.grade_text_errors.map((c) => [c.name, c] as const))("gradeText throws: %s", (_, c) => {
    expect(() => gradeText(c.answer, c.accepted)).toThrow(c.error);
  });

  it.each(table.grade_choice.map((c) => [c.name, c] as const))("gradeChoice: %s", (_, c) => {
    expect(gradeChoice(c.choice, c.correct, c.options)).toEqual({
      verdict: c.verdict,
      correct_answer: c.correct_answer,
      tip: null,
      diff: [],
    });
  });

  it.each(table.grade_taps.map((c) => [c.name, c] as const))("gradeTaps: %s", (_, c) => {
    const result = gradeTaps(c.taps, c.pairs);
    expect([result.grade.verdict, result.wrongTaps, result.grade.correct_answer]).toEqual([
      c.verdict,
      c.wrong_taps,
      c.correct_answer,
    ]);
  });
});
