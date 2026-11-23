/**
 * Provisional grading against the offline answer key (M7-02; docs/05-API.md → Offline answer key).
 * Only used when POST /attempts can't reach the server. The verdict is shown to the learner with
 * an "offline" note and never sent anywhere: the queued attempt carries the raw answer and the
 * server re-grades it when it syncs (CLAUDE.md rule 8).
 */
import { gradeChoice, gradeTaps, gradeText, type Grade } from "@/lib/grading";
import type { Answer, AttemptResult, ItemDTO } from "@/lib/lesson/types";

/** Per item, from GET /lessons/{id}?offline=1. Missing fields come back as null or are left out. */
export interface AnswerKey {
  /** choose_*: the index of the correct option as shown. */
  correct?: number | null;
  /** listen_type: the accepted answers (the first is canonical). */
  accepted?: string[] | null;
  /** listen_type: diacritics must match (the item's flag). */
  strict?: boolean | null;
}

export type AnswerKeys = ReadonlyMap<string, AnswerKey>;

/** The `answer_key` of each item in an `?offline=1` lesson payload. */
export function answerKeysOf(payload: unknown): Map<string, AnswerKey> {
  const keys = new Map<string, AnswerKey>();
  const items = (payload as { items?: unknown } | null)?.items;
  if (!Array.isArray(items)) return keys;
  for (const item of items as Array<{ id?: unknown; answer_key?: AnswerKey | null }>) {
    if (typeof item.id === "string" && item.answer_key) keys.set(item.id, item.answer_key);
  }
  return keys;
}

/** match_pairs: the pairs as [left text, right text] in left-tile order, and the taps as pair indexes. */
function pairsGrade(item: ItemDTO, taps: Array<[string, string]>): { grade: Grade; wrongTaps: number } | null {
  const tiles = item.pairs;
  if (!tiles) return null;
  const order = tiles.left.map((t) => t.key);
  const pairs: Array<[string, string]> = [];
  for (const left of tiles.left) {
    const right = tiles.right.find((t) => t.key === left.key);
    if (!right) return null;
    pairs.push([left.text, right.text]);
  }
  const indexOf = (list: typeof tiles.left, id: string): number => {
    const key = list.find((t) => t.id === id)?.key;
    return key === undefined ? -1 : order.indexOf(key);
  };
  // An unknown tile id becomes -1 on the left and -2 on the right: never a match.
  const indexed = taps.map(([l, r]): [number, number] => {
    const li = indexOf(tiles.left, l);
    const ri = indexOf(tiles.right, r);
    return [li, ri < 0 ? -2 : ri];
  });
  return gradeTaps(indexed, pairs);
}

/**
 * The provisional result for an answer, shaped like the server's AttemptResult so the player
 * shows its usual feedback. Null when the key can't grade it (no key for this item, or a shape
 * that doesn't fit): the player then reports the network error as before.
 */
export function gradeProvisionally(item: ItemDTO, answer: Answer, key: AnswerKey | undefined, hintsUsed: number): AttemptResult | null {
  let grade: Grade | null = null;
  let hints = hintsUsed;
  try {
    if ("choice" in answer && typeof key?.correct === "number" && item.options) {
      grade = gradeChoice(answer.choice, key.correct, item.options);
    } else if ("text" in answer && key?.accepted?.length) {
      grade = gradeText(answer.text, key.accepted, { strict: key.strict === true });
    } else if ("taps" in answer && item.type === "match_pairs") {
      const graded = pairsGrade(item, answer.taps);
      if (graded) {
        grade = graded.grade;
        hints = graded.wrongTaps;
      }
    }
  } catch {
    grade = null;
  }
  if (!grade) return null;
  return {
    verdict: grade.verdict,
    correct_answer: grade.correct_answer,
    tip: grade.tip,
    diff: grade.diff,
    hints_used: hints,
    explanation: null,
    // The server returns the lexemes with its verdict; offline there are none to show.
    lexemes: [],
    // No XP is promised offline: the server decides it when the answer syncs.
    xp_delta: 0,
  };
}
