import type { Tile } from "./types";

/**
 * After a match_pairs attempt, which of the learner's pairs were right.
 *
 * The API doesn't send the pairing before an attempt (tile ids are opaque), so pairs can't be
 * judged one by one while the learner taps. After the attempt, `correct_answer` lists the
 * pairs as "left = right; …". We compare against segments built from the known tile texts
 * instead of parsing, so texts containing "=" or ";" can't confuse it. Returns null when
 * the answer can't be matched (then the tiles just aren't marked).
 */
export function judgePairs(
  correctAnswer: string | null,
  tiles: { left: Tile[]; right: Tile[] },
  pairs: Array<[string, string]>,
): Map<string, boolean> | null {
  if (!correctAnswer) return null;
  const segments = new Set(correctAnswer.split("; ").map((s) => s.normalize("NFC")));
  const text = (side: Tile[], id: string) => side.find((t) => t.id === id)?.text;
  const verdicts = new Map<string, boolean>();
  for (const [l, r] of pairs) {
    const lt = text(tiles.left, l);
    const rt = text(tiles.right, r);
    if (lt === undefined || rt === undefined) return null;
    const ok = segments.has(`${lt} = ${rt}`.normalize("NFC"));
    verdicts.set(l, ok);
    verdicts.set(r, ok);
  }
  return verdicts;
}
