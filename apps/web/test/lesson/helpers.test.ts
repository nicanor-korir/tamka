import { afterEach, describe, expect, it } from "vitest";
import { readCookie } from "@/lib/lesson/api";
import { judgePairs } from "@/lib/lesson/pairs";
import { formatDuration, formatNextReview, parseResult } from "@/lib/lesson/result";
import { SKIP_LISTENING_KEY, SKIP_LISTENING_MS, isListeningSkipped, skipListening } from "@/lib/lesson/skipListening";
import { insertAtCaret, markDiff, nfcCaret } from "@/lib/lesson/text";
import { matchPairs } from "./fixtures";

afterEach(() => localStorage.clear());

describe("insertAtCaret", () => {
  it("inserts at the caret and returns the caret after the letter", () => {
    expect(insertAtCaret("W mwega?", 1, 1, "ĩ")).toEqual({ value: "Wĩ mwega?", caret: 2 });
  });

  it("replaces a selection", () => {
    expect(insertAtCaret("Wi mwega?", 1, 2, "ĩ")).toEqual({ value: "Wĩ mwega?", caret: 2 });
  });

  it("returns NFC even when the input held a decomposed letter", () => {
    const decomposed = "Wĩ mwega"; // i + combining tilde
    const out = insertAtCaret(decomposed, decomposed.length, decomposed.length, "?");
    expect(out.value).toBe("Wĩ mwega?");
    expect(out.value).toBe(out.value.normalize("NFC"));
    expect(out.caret).toBe(out.value.length);
  });

  it("clamps out-of-range carets", () => {
    expect(insertAtCaret("ab", 9, 9, "ũ")).toEqual({ value: "abũ", caret: 3 });
  });

  it("maps a raw caret through NFC", () => {
    expect(nfcCaret("Wĩ x", 3)).toBe(2);
  });
});

describe("markDiff", () => {
  it("marks the letter the server flagged (position in the normalized answer)", () => {
    const segs = markDiff("Wĩ mwega?", [{ pos: 1, expected: "ĩ", got: "i" }]);
    expect(segs).toEqual([
      { text: "W", wrong: false },
      { text: "ĩ", wrong: true },
      { text: " mwega?", wrong: false },
    ]);
  });

  it("maps positions past stripped punctuation and leading space", () => {
    // normalize("¿ Ũhoro waku?") = "ũhoro waku": pos 0 is Ũ at display index 2.
    const segs = markDiff("¿ Ũhoro waku?", [{ pos: 0, expected: "ũ", got: "u" }]);
    expect(segs.find((s) => s.wrong)?.text).toBe("Ũ");
  });

  it("drops marks that don't line up", () => {
    expect(markDiff("Nĩ wega", [{ pos: 4, expected: "ĩ", got: "i" }]).some((s) => s.wrong)).toBe(false);
  });
});

describe("Can't listen now storage", () => {
  const now = Date.parse("2026-11-22T10:00:00Z");

  it("skips listening for 15 minutes", () => {
    expect(isListeningSkipped(now)).toBe(false);
    expect(skipListening(now)).toBe(now + SKIP_LISTENING_MS);
    expect(localStorage.getItem(SKIP_LISTENING_KEY)).toBe(String(now + 15 * 60 * 1000));
    expect(isListeningSkipped(now + 14 * 60 * 1000)).toBe(true);
    expect(isListeningSkipped(now + 15 * 60 * 1000)).toBe(false);
  });

  it("survives storage that throws", () => {
    const broken = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };
    expect(isListeningSkipped(now, broken)).toBe(false);
    expect(skipListening(now, broken)).toBe(now + SKIP_LISTENING_MS);
  });

  it("ignores garbage", () => {
    localStorage.setItem(SKIP_LISTENING_KEY, "soon");
    expect(isListeningSkipped(now)).toBe(false);
  });
});

describe("judgePairs", () => {
  const tiles = matchPairs.pairs!;
  const answer = "Nĩ wega = thank you; Wĩ mwega? = Are you well?";

  it("marks each submitted pair right or wrong from the correct answer", () => {
    const v = judgePairs(answer, tiles, [
      ["a1", "b1"],
      ["a2", "b2"],
    ]);
    expect(v?.get("a1")).toBe(false);
    expect(v?.get("b2")).toBe(false);
    const ok = judgePairs(answer, tiles, [
      ["a1", "b2"],
      ["a2", "b1"],
    ]);
    expect([...(ok?.values() ?? [])].every(Boolean)).toBe(true);
  });

  it("gives up on unknown tiles or no answer", () => {
    expect(judgePairs(null, tiles, [])).toBeNull();
    expect(judgePairs(answer, tiles, [["zz", "b1"]])).toBeNull();
  });
});

describe("result helpers", () => {
  it("formats durations", () => {
    expect(formatDuration(340_000)).toBe("5:40");
    expect(formatDuration(4_000)).toBe("0:04");
    expect(formatDuration(3_725_000)).toBe("1:02:05");
  });

  it("formats next review dates by calendar day", () => {
    const now = new Date(2026, 10, 22, 23, 0);
    expect(formatNextReview(new Date(2026, 10, 22, 23, 30).toISOString(), now)).toBe("today");
    expect(formatNextReview(new Date(2026, 10, 23, 1, 0).toISOString(), now)).toBe("tomorrow");
    expect(formatNextReview(new Date(2026, 10, 25, 9, 0).toISOString(), now)).toBe("in 3 days");
  });

  it("only accepts a stored result for the same lesson", () => {
    const raw = JSON.stringify({ lessonId: "a", lang: "sw", title: "t", result: { xp: 1, accuracy: 1, duration_ms: 1, new_words: [], streak: null } });
    expect(parseResult(raw, "a")?.result.xp).toBe(1);
    expect(parseResult(raw, "b")).toBeNull();
    expect(parseResult("{", "a")).toBeNull();
  });

  it("reads cookies", () => {
    expect(readCookie("tamka_csrf", "a=1; tamka_csrf=abc%3D; b=2")).toBe("abc=");
    expect(readCookie("tamka_csrf", "a=1")).toBeNull();
  });
});
