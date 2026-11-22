/**
 * The reviewer's correction editor (M5-03) as data: a draft from the item, and the `correction`
 * for POST /reviewer/tasks/{id}/decision with only the fields that changed (docs/05 → Trust loop).
 * Text is trimmed and NFC (CLAUDE.md rule 3). `answer` is replaced whole by the API, so a changed
 * answer is sent complete (other keys such as strict_diacritics kept).
 */
import { nfc } from "@/lib/lesson/text";
import type { Correction, ReviewItem } from "./types";

export interface Draft {
  explanation: string;
  /** choose_meaning / choose_target. */
  options: string[];
  correct: number;
  /** listen_type: one accepted answer per line. */
  accepted: string;
}

export const editsAnswer = (type: ReviewItem["type"]): "options" | "accepted" | null =>
  type === "choose_meaning" || type === "choose_target" ? "options" : type === "listen_type" ? "accepted" : null;

export function draftFrom(item: ReviewItem): Draft {
  return {
    explanation: item.explanation ?? "",
    options: [...(item.answer.options ?? [])],
    correct: item.answer.correct ?? 0,
    accepted: (item.answer.accepted ?? []).join("\n"),
  };
}

const clean = (s: string): string => nfc(s.trim());
const lines = (s: string): string[] => s.split("\n").map(clean).filter(Boolean);
const same = (a: string[], b: string[]): boolean => a.length === b.length && a.every((x, i) => x === b[i]);

export type CorrectionResult = { ok: true; correction: Correction | null } | { ok: false; error: string };

/** The changed fields, `null` when nothing changed, or why the draft can't be sent. */
export function correctionFrom(item: ReviewItem, draft: Draft): CorrectionResult {
  const correction: Correction = {};
  const explanation = clean(draft.explanation);
  if (explanation !== clean(item.explanation ?? "")) correction.explanation = explanation;

  const kind = editsAnswer(item.type);
  if (kind === "options") {
    const options = draft.options.map(clean);
    if (options.some((o) => !o)) return { ok: false, error: "Every option needs some text." };
    if (new Set(options).size !== options.length) return { ok: false, error: "Two options are the same." };
    const before = (item.answer.options ?? []).map(clean);
    if (!same(options, before) || draft.correct !== (item.answer.correct ?? 0)) {
      correction.answer = { ...item.answer, options, correct: draft.correct };
    }
  } else if (kind === "accepted") {
    const accepted = lines(draft.accepted);
    if (accepted.length === 0) return { ok: false, error: "Add at least one accepted answer." };
    if (!same(accepted, (item.answer.accepted ?? []).map(clean))) correction.answer = { ...item.answer, accepted };
  }
  return { ok: true, correction: Object.keys(correction).length > 0 ? correction : null };
}
