import { describe, expect, it } from "vitest";
import { answerKeysOf, gradeProvisionally } from "@/lib/offline/provisional";
import { chooseMeaning, listenType, matchPairs } from "../lesson/fixtures";

describe("answerKeysOf", () => {
  it("reads each item's answer_key from an ?offline=1 payload, nulls and all", () => {
    const keys = answerKeysOf({
      items: [
        { id: "a", answer_key: { correct: 2, accepted: null, strict: null } },
        { id: "b", answer_key: { correct: null, accepted: ["Wĩ mwega?"], strict: false } },
        { id: "c" },
      ],
    });
    expect([...keys.keys()]).toEqual(["a", "b"]);
    expect(keys.get("a")?.correct).toBe(2);
  });

  it("is empty for anything else", () => {
    expect(answerKeysOf(null).size).toBe(0);
    expect(answerKeysOf({ items: "nope" }).size).toBe(0);
  });
});

describe("gradeProvisionally", () => {
  it("grades a choice against the index as shown", () => {
    expect(gradeProvisionally(chooseMeaning, { choice: 1 }, { correct: 1 }, 0)).toMatchObject({ verdict: "correct", correct_answer: "Thank you", xp_delta: 0, lexemes: [] });
    expect(gradeProvisionally(chooseMeaning, { choice: 0 }, { correct: 1 }, 0)?.verdict).toBe("incorrect");
  });

  it("is tilde-tolerant for typed answers unless the item is strict", () => {
    const almost = gradeProvisionally(listenType, { text: "Wi mwega" }, { accepted: ["Wĩ mwega?"], strict: false }, 0);
    expect(almost).toMatchObject({ verdict: "almost", tip: "Mind the tilde: Wĩ mwega?" });
    expect(almost?.diff).toEqual([{ pos: 1, expected: "ĩ", got: "i" }]);
    expect(gradeProvisionally(listenType, { text: "Wi mwega" }, { accepted: ["Wĩ mwega?"], strict: true }, 0)?.verdict).toBe("incorrect");
  });

  it("replays a match_pairs tap log with the tiles' pair keys and counts wrong taps", () => {
    const graded = gradeProvisionally(
      matchPairs,
      {
        taps: [
          ["a1", "b1"], // wrong
          ["a1", "b2"],
          ["a2", "b1"],
        ],
      },
      undefined,
      0,
    );
    expect(graded).toMatchObject({ verdict: "correct", hints_used: 1, correct_answer: "Nĩ wega = thank you; Wĩ mwega? = Are you well?" });
    expect(gradeProvisionally(matchPairs, { taps: [["a1", "b2"]] }, undefined, 0)?.verdict).toBe("incorrect");
  });

  it("can't grade without a key (or with one that doesn't fit)", () => {
    expect(gradeProvisionally(chooseMeaning, { choice: 1 }, undefined, 0)).toBeNull();
    expect(gradeProvisionally(chooseMeaning, { choice: 1 }, { correct: 9 }, 0)).toBeNull();
    expect(gradeProvisionally(listenType, { text: "x" }, { accepted: [] }, 0)).toBeNull();
  });
});
