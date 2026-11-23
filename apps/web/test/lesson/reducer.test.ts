import { describe, expect, it } from "vitest";
import {
  answerFor,
  currentItem,
  hasListeningAhead,
  hintsOf,
  initialLessonState,
  lessonReducer,
  progressOf,
  upcomingAudioUrls,
  type LessonAction,
  type LessonState,
} from "@/lib/lesson/reducer";
import type { ItemDTO } from "@/lib/lesson/types";
import { chooseMeaning, chooseTarget, lesson, listenType, matchPairs, result } from "./fixtures";

const T0 = Date.parse("2026-11-22T10:00:00Z");

function start(items: ItemDTO[], skipListening = false): LessonState {
  return lessonReducer(initialLessonState, { type: "loaded", payload: lesson(items), now: T0, skipListening });
}

const run = (state: LessonState, ...actions: LessonAction[]) => actions.reduce(lessonReducer, state);

/** Select option 0, check, grade with `verdict`, continue. */
function answerChoice(state: LessonState, verdict: "correct" | "almost" | "incorrect"): LessonState {
  return run(state, { type: "select", index: 0 }, { type: "check" }, { type: "graded", result: result({ verdict }) }, { type: "continue", now: T0 + 1 });
}

describe("lessonReducer", () => {
  it("starts in loading, then answers the first playable item", () => {
    expect(initialLessonState.phase).toBe("loading");
    const s = start([chooseMeaning, chooseTarget]);
    expect(s.phase).toBe("answering");
    expect(currentItem(s)?.id).toBe(chooseMeaning.id);
    expect(s.total).toBe(2);
    expect(s.lessonSessionId).toBe("session-token-ki");
    expect(s.startedAtMs).toBe(T0);
    expect(progressOf(s)).toEqual({ value: 0, max: 2 });
  });

  it("resumes an unfinished run: done items are skipped and already count on the progress bar", () => {
    const items = [chooseMeaning, chooseTarget, listenType, matchPairs];
    const payload = { ...lesson(items), resume: { done_item_ids: [chooseMeaning.id, chooseTarget.id, "gone.item"] } };
    let s = lessonReducer(initialLessonState, { type: "loaded", payload, now: T0, skipListening: false });
    expect(currentItem(s)?.id).toBe(listenType.id);
    expect(s.queue).toEqual([listenType.id, matchPairs.id]);
    expect(s.resumed).toBe(2);
    expect(s.total).toBe(4);
    expect(progressOf(s)).toEqual({ value: 2, max: 4 });
    expect(s.lessonSessionId).toBe("session-token-ki"); // the resumed token comes from the server
    // Everything done already (e.g. completion failed last time): straight to complete.
    const all = { ...lesson([chooseMeaning]), resume: { done_item_ids: [chooseMeaning.id] } };
    s = lessonReducer(initialLessonState, { type: "loaded", payload: all, now: T0, skipListening: false });
    expect(s.phase).toBe("complete");
    expect(s.finished).toEqual([chooseMeaning.id]);
  });

  it("keeps Check disabled until a choice is made (select ≠ submit)", () => {
    const s = start([chooseMeaning]);
    expect(answerFor(s)).toBeNull();
    expect(lessonReducer(s, { type: "check" })).toBe(s);
    const selected = lessonReducer(s, { type: "select", index: 2 });
    expect(selected.phase).toBe("answering");
    expect(answerFor(selected)).toEqual({ choice: 2 });
    expect(lessonReducer(selected, { type: "check" }).phase).toBe("checking");
  });

  it("ignores out-of-range keys", () => {
    const s = start([chooseTarget]); // 3 options
    expect(lessonReducer(s, { type: "select", index: 3 })).toBe(s);
  });

  it("goes answering → checking → feedback → next → complete", () => {
    let s = start([chooseMeaning, chooseTarget]);
    s = run(s, { type: "select", index: 1 }, { type: "check" });
    expect(s.phase).toBe("checking");
    s = lessonReducer(s, { type: "graded", result: result() });
    expect(s.phase).toBe("feedback");
    expect(progressOf(s).value).toBe(1);
    s = lessonReducer(s, { type: "continue", now: T0 + 5000 });
    expect(s.phase).toBe("answering");
    expect(currentItem(s)?.id).toBe(chooseTarget.id);
    expect(s.selection).toEqual({ kind: "choice", index: null });
    expect(s.itemShownAt).toBe(T0 + 5000);
    s = answerChoice(s, "correct");
    expect(s.phase).toBe("complete");
    expect(progressOf(s)).toEqual({ value: 2, max: 2 });
  });

  it("re-queues an incorrect item once, at the end", () => {
    let s = start([chooseMeaning, chooseTarget]);
    s = answerChoice(s, "incorrect");
    expect(s.queue).toEqual([chooseTarget.id, chooseMeaning.id]);
    expect(progressOf(s).value).toBe(0);
    s = answerChoice(s, "correct"); // chooseTarget
    expect(currentItem(s)?.id).toBe(chooseMeaning.id);
    // Wrong again: not re-queued a second time; the lesson ends.
    s = answerChoice(s, "incorrect");
    expect(s.phase).toBe("complete");
    expect(progressOf(s)).toEqual({ value: 2, max: 2 });
  });

  it("does not re-queue an almost (accepted with a tip)", () => {
    let s = start([listenType, chooseTarget]);
    s = run(s, { type: "type", value: "Wi mwega?" }, { type: "check" }, { type: "graded", result: result({ verdict: "almost" }) });
    expect(s.queue).toEqual([listenType.id, chooseTarget.id]);
    expect(s.finished).toEqual([listenType.id]);
    s = lessonReducer(s, { type: "continue", now: T0 });
    expect(currentItem(s)?.id).toBe(chooseTarget.id);
  });

  it("returns to answering with an error when the check fails", () => {
    let s = run(start([chooseMeaning]), { type: "select", index: 0 }, { type: "check" });
    s = lessonReducer(s, { type: "checkFailed", message: "offline" });
    expect(s.phase).toBe("answering");
    expect(s.error).toBe("offline");
    expect(s.selection).toEqual({ kind: "choice", index: 0 });
  });

  it("needs a non-blank typed answer and sends it NFC", () => {
    let s = start([listenType]);
    expect(answerFor(lessonReducer(s, { type: "type", value: "   " }))).toBeNull();
    s = lessonReducer(s, { type: "type", value: " Wĩ mwega? " });
    expect(answerFor(s)).toEqual({ text: "Wĩ mwega?" });
  });

  it("matches tiles whose keys agree and logs every tap in order, wrong ones included", () => {
    let s = start([matchPairs]);
    // a1 (Nĩ wega) + b1 (Are you well?): different keys → wrong tap, selection resets.
    s = run(s, { type: "tapTile", side: "left", id: "a1" }, { type: "tapTile", side: "right", id: "b1" });
    expect(s.selection).toMatchObject({ left: null, right: null, matched: [], wrong: ["a1", "b1"], misses: 1, taps: [["a1", "b1"]] });
    expect(hintsOf(s)).toBe(1);
    expect(answerFor(s)).toBeNull();

    // Right side first works too; the next pick clears the wrong marks.
    s = run(s, { type: "tapTile", side: "right", id: "b2" });
    expect(s.selection).toMatchObject({ right: "b2", wrong: null });
    s = run(s, { type: "tapTile", side: "left", id: "a1" });
    expect(s.selection).toMatchObject({ matched: ["a1", "b2"], wrong: null, misses: 1 });

    // Matched tiles can't be tapped again.
    const same = lessonReducer(s, { type: "tapTile", side: "left", id: "a1" });
    expect(same.selection).toEqual(s.selection);

    s = run(s, { type: "tapTile", side: "left", id: "a2" }, { type: "tapTile", side: "right", id: "b1" });
    expect(answerFor(s)).toEqual({
      taps: [
        ["a1", "b1"],
        ["a1", "b2"],
        ["a2", "b1"],
      ],
    });
    expect(hintsOf(s)).toBe(1);
  });

  it("toggles a picked tile off and ignores unknown tiles", () => {
    let s = start([matchPairs]);
    s = run(s, { type: "tapTile", side: "left", id: "a1" }, { type: "tapTile", side: "left", id: "a1" });
    expect(s.selection).toMatchObject({ left: null, taps: [] });
    s = run(s, { type: "tapTile", side: "left", id: "a1" }, { type: "tapTile", side: "left", id: "a2" });
    expect(s.selection).toMatchObject({ left: "a2", taps: [] });
    expect(lessonReducer(s, { type: "tapTile", side: "right", id: "nope" }).selection).toEqual(s.selection);
    expect(lessonReducer(s, { type: "tapTile", side: "right", id: "a1" }).selection).toEqual(s.selection);
  });

  it("re-queues match_pairs once when the server says incorrect, whatever the client thought", () => {
    let s = start([matchPairs, chooseTarget]);
    s = run(
      s,
      { type: "tapTile", side: "left", id: "a1" },
      { type: "tapTile", side: "right", id: "b2" },
      { type: "tapTile", side: "left", id: "a2" },
      { type: "tapTile", side: "right", id: "b1" },
      { type: "check" },
      { type: "graded", result: result({ verdict: "incorrect" }) },
    );
    expect(s.queue).toEqual([matchPairs.id, chooseTarget.id, matchPairs.id]);
    s = run(s, { type: "continue", now: T0 }, { type: "select", index: 0 }, { type: "check" }, { type: "graded", result: result() }, { type: "continue", now: T0 });
    // Fresh tiles on the second pass.
    expect(currentItem(s)?.id).toBe(matchPairs.id);
    expect(s.selection).toMatchObject({ matched: [], taps: [], misses: 0 });
  });

  it("drops listening items without audio, and unsupported types", () => {
    const missing: ItemDTO = { ...listenType, audio_status: "missing", audio_url: undefined };
    const speak: ItemDTO = { ...chooseTarget, id: "x.speak", type: "speak_compare" };
    const s = start([missing, speak, chooseTarget]);
    expect(s.queue).toEqual([chooseTarget.id]);
    expect(s.total).toBe(1);
  });

  it("skips listening items while 'Can't listen now' is active at load", () => {
    const s = start([listenType, chooseMeaning], true);
    expect(s.queue).toEqual([chooseMeaning.id]);
    expect(s.listeningSkipped).toBe(true);
    expect(hasListeningAhead(s)).toBe(false);
  });

  it("'Can't listen now' removes listening items from the queue without counting them wrong", () => {
    let s = start([chooseMeaning, listenType, chooseTarget]);
    expect(hasListeningAhead(s)).toBe(true);
    s = lessonReducer(s, { type: "select", index: 1 });
    s = lessonReducer(s, { type: "skipListening", now: T0 + 10 });
    expect(s.queue).toEqual([chooseMeaning.id, chooseTarget.id]);
    expect(s.total).toBe(2);
    // The current item wasn't a listening one, so its selection survives.
    expect(s.selection).toEqual({ kind: "choice", index: 1 });
    expect(s.finished).toEqual([]);
  });

  it("'Can't listen now' on a listening item moves on to the next item", () => {
    let s = start([listenType, chooseTarget]);
    s = lessonReducer(s, { type: "skipListening", now: T0 + 10 });
    expect(currentItem(s)?.id).toBe(chooseTarget.id);
    expect(s.itemShownAt).toBe(T0 + 10);
    expect(s.total).toBe(1);
    s = lessonReducer(start([listenType]), { type: "skipListening", now: T0 });
    expect(s.phase).toBe("complete");
  });

  it("opens and cancels the quit confirmation; Check and Continue wait while it's open", () => {
    let s = run(start([chooseMeaning]), { type: "select", index: 0 }, { type: "openQuit" });
    expect(s.quitOpen).toBe(true);
    expect(lessonReducer(s, { type: "check" })).toBe(s);
    s = lessonReducer(s, { type: "closeQuit" });
    expect(s.quitOpen).toBe(false);
    expect(lessonReducer(s, { type: "check" }).phase).toBe("checking");
  });

  it("ignores answers outside the answering phase", () => {
    const s = run(start([chooseMeaning]), { type: "select", index: 0 }, { type: "check" });
    expect(lessonReducer(s, { type: "select", index: 2 })).toBe(s);
    expect(lessonReducer(s, { type: "continue", now: T0 })).toBe(s);
  });
});

describe("upcomingAudioUrls (M7-02 audio preload)", () => {
  it("is the current and next item's clips, in order, without duplicates or gaps", () => {
    // chooseTarget has no clip; listenType shares nothing with chooseMeaning's clip.
    const state = start([chooseMeaning, chooseTarget, listenType]);
    expect(upcomingAudioUrls(state)).toEqual(["https://audio.example/ni-wega.opus"]);
    expect(upcomingAudioUrls(state, 2)).toEqual(["https://audio.example/ni-wega.opus", "https://audio.example/wi-mwega.opus"]);
    const next = answerChoice(state, "correct");
    expect(upcomingAudioUrls(next)).toEqual(["https://audio.example/wi-mwega.opus"]);
  });

  it("is empty before the lesson loads", () => {
    expect(upcomingAudioUrls(initialLessonState)).toEqual([]);
  });
});
