/**
 * The lesson player state machine (docs/03-ARCHITECTURE.md → Lesson player state machine).
 *
 *   loading → answering ─select─► answering(selected) ─check─► checking ─graded─► feedback
 *      ▲                                                                            │
 *      └──────────── continue: next item (wrong items re-queued once at the end) ◄──┘
 *                                         └── queue empty ──► complete
 *
 * Pure: no clock, storage or network in here. Timestamps arrive on the actions.
 */
import type { Answer, AttemptResult, ItemDTO, LessonInfo, LessonPayload } from "./types";

export type Selection =
  | { kind: "choice"; index: number | null }
  | { kind: "text"; value: string }
  | {
      kind: "pairs";
      /** The tile picked on each side, waiting for one on the other side. */
      left: string | null;
      right: string | null;
      /** Tiles already matched (their keys agreed). */
      matched: string[];
      /** Every tap so far, in order, wrong ones included: [leftId, rightId]. Sent as the answer. */
      taps: Array<[string, string]>;
      /** The last tap if it was wrong (those tiles shake and show "Not this one"). */
      wrong: [string, string] | null;
      /** Wrong taps so far (sent as hints_used; the server recounts). */
      misses: number;
    };

export type Phase = "loading" | "answering" | "checking" | "feedback" | "complete";

export interface LessonState {
  phase: Phase;
  lesson: LessonInfo | null;
  items: Record<string, ItemDTO>;
  /** Item ids still to play; the head is the current item. */
  queue: string[];
  /** Items already re-queued once (a second miss doesn't re-queue again). */
  requeued: string[];
  /** Items that are done: accepted, or missed twice. Drives the progress bar. */
  finished: string[];
  /** Items in this run (after skipping unplayable or listening items). */
  total: number;
  /** Items already finished in an unfinished run the server resumed (GET /lessons → resume). */
  resumed: number;
  selection: Selection | null;
  feedback: AttemptResult | null;
  /** The answer that produced `feedback`. */
  submitted: Answer | null;
  /**
   * `feedback` was graded on the device because the API was unreachable (M7-02): provisional, and
   * the attempt waits in the offline queue for the server to re-grade it.
   */
  feedbackOffline: boolean;
  /** Some answer of this run went to the offline queue: later ones queue behind it, in order. */
  queuedOffline: boolean;
  error: string | null;
  quitOpen: boolean;
  listeningSkipped: boolean;
  /** From GET /lessons/{id}; sent back to POST /lessons/{id}/complete (server-side clock). */
  lessonSessionId: string | null;
  /** Epoch ms the run started, only for the displayed duration (duration_ms). */
  startedAtMs: number;
  /** Epoch ms when the current item was shown (for latency_ms). */
  itemShownAt: number;
}

export type LessonAction =
  | { type: "loaded"; payload: LessonPayload; now: number; skipListening: boolean }
  | { type: "select"; index: number }
  | { type: "type"; value: string }
  | { type: "tapTile"; side: "left" | "right"; id: string }
  | { type: "check" }
  | { type: "graded"; result: AttemptResult; offline?: boolean }
  | { type: "checkFailed"; message: string }
  | { type: "continue"; now: number }
  | { type: "skipListening"; now: number }
  | { type: "openQuit" }
  | { type: "closeQuit" };

export const initialLessonState: LessonState = {
  phase: "loading",
  lesson: null,
  items: {},
  queue: [],
  requeued: [],
  finished: [],
  total: 0,
  resumed: 0,
  selection: null,
  feedback: null,
  submitted: null,
  feedbackOffline: false,
  queuedOffline: false,
  error: null,
  quitOpen: false,
  listeningSkipped: false,
  lessonSessionId: null,
  startedAtMs: 0,
  itemShownAt: 0,
};

/** Items that need the learner to listen (skipped by "Can't listen now"). */
export const isListeningItem = (item: ItemDTO): boolean => item.type === "listen_type";

/** Whether this player can show the item at all. */
export function isPlayable(item: ItemDTO): boolean {
  if (item.type === "speak_compare") return false; // v2
  // docs/05: no audio yet (Nandi) → "Audio coming soon" and listening items are skipped.
  if (isListeningItem(item) && item.audio_status === "missing") return false;
  if ((item.type === "choose_meaning" || item.type === "choose_target") && !item.options?.length) return false;
  if (item.type === "match_pairs" && !item.pairs?.left.length) return false;
  return true;
}

export function selectionFor(item: ItemDTO): Selection {
  switch (item.type) {
    case "listen_type":
      return { kind: "text", value: "" };
    case "match_pairs":
      return { kind: "pairs", left: null, right: null, matched: [], taps: [], wrong: null, misses: 0 };
    default:
      return { kind: "choice", index: null };
  }
}

export function currentItem(state: LessonState): ItemDTO | null {
  const id = state.queue[0];
  return id === undefined ? null : (state.items[id] ?? null);
}

/**
 * Audio to have ready (M7-02): the current item's clip and the next `ahead` items' clips, in queue
 * order, without duplicates. The player preloads them so Play starts at once.
 */
export function upcomingAudioUrls(state: LessonState, ahead = 1): string[] {
  const urls: string[] = [];
  for (const id of state.queue.slice(0, ahead + 1)) {
    const url = state.items[id]?.audio_url;
    if (url && !urls.includes(url)) urls.push(url);
  }
  return urls;
}

/** The answer to send, or null while Check must stay disabled. */
export function answerFor(state: LessonState): Answer | null {
  const item = currentItem(state);
  const sel = state.selection;
  if (!item || !sel) return null;
  if (sel.kind === "choice") return sel.index === null ? null : { choice: sel.index };
  if (sel.kind === "text") {
    const text = sel.value.normalize("NFC").trim();
    return text ? { text } : null;
  }
  const needed = (item.pairs?.left.length ?? 0) + (item.pairs?.right.length ?? 0);
  return needed > 0 && sel.matched.length === needed ? { taps: sel.taps } : null;
}

const unique = (ids: string[]): string[] => [...new Set(ids)];

function nextItem(state: LessonState, queue: string[], now: number): LessonState {
  const head = queue[0];
  const item = head === undefined ? undefined : state.items[head];
  return {
    ...state,
    queue,
    phase: item ? "answering" : "complete",
    selection: item ? selectionFor(item) : null,
    feedback: null,
    submitted: null,
    feedbackOffline: false,
    error: null,
    itemShownAt: now,
  };
}

/**
 * One tile tap in match_pairs. A left + right pick is one tap: equal keys match both tiles,
 * different keys are a wrong tap (shake, reset). This is provisional, instant feedback only;
 * the server replays the tap log and its verdict is the truth (CLAUDE.md rule 8).
 */
function tapTile(sel: Extract<Selection, { kind: "pairs" }>, item: ItemDTO, side: "left" | "right", id: string): Selection {
  const tiles = item.pairs;
  if (!tiles || sel.matched.includes(id)) return sel;
  if (!(side === "left" ? tiles.left : tiles.right).some((t) => t.id === id)) return sel;
  const left = side === "left" ? (sel.left === id ? null : id) : sel.left;
  const right = side === "right" ? (sel.right === id ? null : id) : sel.right;
  if (left === null || right === null) return { ...sel, left, right, wrong: null };

  const tap: [string, string] = [left, right];
  const taps = [...sel.taps, tap];
  const keyOf = (list: typeof tiles.left, tid: string) => list.find((t) => t.id === tid)?.key;
  const lk = keyOf(tiles.left, left);
  if (lk !== undefined && lk === keyOf(tiles.right, right)) {
    return { ...sel, left: null, right: null, taps, matched: [...sel.matched, left, right], wrong: null };
  }
  return { ...sel, left: null, right: null, taps, wrong: tap, misses: sel.misses + 1 };
}

export function lessonReducer(state: LessonState, action: LessonAction): LessonState {
  switch (action.type) {
    case "loaded": {
      const items = Object.fromEntries(action.payload.items.map((i) => [i.id, i]));
      const playable = action.payload.items
        .filter((i) => isPlayable(i) && !(action.skipListening && isListeningItem(i)))
        .map((i) => i.id);
      // Resume (server-driven): items finished in the unfinished run count as done already.
      const done = new Set(action.payload.resume?.done_item_ids ?? []);
      const finished = playable.filter((id) => done.has(id));
      const queue = playable.filter((id) => !done.has(id));
      return nextItem(
        {
          ...initialLessonState,
          lesson: action.payload.lesson,
          items,
          finished,
          resumed: finished.length,
          total: playable.length,
          listeningSkipped: action.skipListening,
          lessonSessionId: action.payload.lesson_session_id,
          startedAtMs: action.now,
        },
        queue,
        action.now,
      );
    }

    case "select": {
      const item = currentItem(state);
      if (state.phase !== "answering" || state.selection?.kind !== "choice" || !item?.options) return state;
      if (action.index < 0 || action.index >= item.options.length) return state;
      return { ...state, selection: { kind: "choice", index: action.index }, error: null };
    }

    case "type":
      if (state.phase !== "answering" || state.selection?.kind !== "text") return state;
      return { ...state, selection: { kind: "text", value: action.value }, error: null };

    case "tapTile": {
      const item = currentItem(state);
      if (state.phase !== "answering" || state.selection?.kind !== "pairs" || !item) return state;
      return { ...state, selection: tapTile(state.selection, item, action.side, action.id), error: null };
    }

    case "check": {
      if (state.phase !== "answering" || state.quitOpen) return state;
      const answer = answerFor(state);
      return answer ? { ...state, phase: "checking", submitted: answer, error: null } : state;
    }

    case "checkFailed":
      if (state.phase !== "checking") return state;
      return { ...state, phase: "answering", submitted: null, error: action.message };

    case "graded": {
      const id = state.queue[0];
      if (state.phase !== "checking" || id === undefined) return state;
      // Almost counts as accepted (docs/05 → Grading rule 6): no re-queue.
      const missed = action.result.verdict === "incorrect";
      const requeue = missed && !state.requeued.includes(id);
      return {
        ...state,
        phase: "feedback",
        feedback: action.result,
        feedbackOffline: action.offline === true,
        queuedOffline: state.queuedOffline || action.offline === true,
        queue: requeue ? [...state.queue, id] : state.queue,
        requeued: requeue ? [...state.requeued, id] : state.requeued,
        finished: requeue ? state.finished : unique([...state.finished, id]),
      };
    }

    case "continue":
      if (state.phase !== "feedback" || state.quitOpen) return state;
      return nextItem(state, state.queue.slice(1), action.now);

    case "skipListening": {
      if (state.phase !== "answering" && state.phase !== "loading") return { ...state, listeningSkipped: true };
      const listening = (id: string) => {
        const item = state.items[id];
        return item !== undefined && isListeningItem(item);
      };
      const removed = unique(state.queue.filter(listening)).filter((id) => !state.finished.includes(id));
      const queue = state.queue.filter((id) => !listening(id));
      const skipped = { ...state, listeningSkipped: true, total: state.total - removed.length };
      // Only reset the screen when the current item itself went away.
      return queue[0] === state.queue[0] ? { ...skipped, queue } : nextItem(skipped, queue, action.now);
    }

    case "openQuit":
      return state.phase === "complete" ? state : { ...state, quitOpen: true };

    case "closeQuit":
      return { ...state, quitOpen: false };
  }
}

/** Wrong taps so far on the current match_pairs item (sent as hints_used). */
export const hintsOf = (state: LessonState): number => (state.selection?.kind === "pairs" ? state.selection.misses : 0);

/** Items done so far, for the progress bar. */
export const progressOf = (state: LessonState): { value: number; max: number } => ({
  value: Math.min(state.finished.length, state.total),
  max: state.total,
});

/** Whether any listening item is still ahead (shows "Can't listen now"). */
export const hasListeningAhead = (state: LessonState): boolean =>
  state.queue.some((id) => {
    const item = state.items[id];
    return item !== undefined && isListeningItem(item);
  });
