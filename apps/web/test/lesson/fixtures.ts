import type { AttemptResult, ItemDTO, LessonPayload } from "@/lib/lesson/types";

/** Shapes mirror GET /v1/lessons/{id} (docs/05). Texts come from content/ki/unit-01-greetings.json. */
export const chooseMeaning: ItemDTO = {
  id: "ki.u01.l01.i02",
  revision: 1,
  type: "choose_meaning",
  prompt: { text: "Nĩ wega", audio: true },
  options: ["Are you well?", "Thank you", "Yes", "How much is it?"],
  audio_status: "ready",
  audio_url: "https://audio.example/ni-wega.opus",
  audio_source: "synthetic",
  trust: "verified",
  lexemes: [{ id: "ki.ni_wega" }],
};

export const chooseTarget: ItemDTO = {
  id: "ki.u01.l01.i03",
  revision: 1,
  type: "choose_target",
  prompt: { text_en: "Are you well?" },
  options: ["Nĩ wega", "Wĩ mwega?", "Tigwo na wega"],
  audio_status: "not_needed",
  trust: "verified",
  lexemes: [{ id: "ki.wi_mwega" }],
};

export const listenType: ItemDTO = {
  id: "ki.u01.l01.i05",
  revision: 1,
  type: "listen_type",
  prompt: { audio: true, hint_en: "Are you well?" },
  audio_status: "ready",
  audio_url: "https://audio.example/wi-mwega.opus",
  audio_source: "synthetic",
  trust: "verified",
  lexemes: [{ id: "ki.wi_mwega" }],
};

export const matchPairs: ItemDTO = {
  id: "ki.u01.l01.i09",
  revision: 1,
  type: "match_pairs",
  prompt: { instruction: "Match the pairs" },
  pairs: {
    left: [
      { id: "a1", text: "Nĩ wega", key: "k-thanks" },
      { id: "a2", text: "Wĩ mwega?", key: "k-well" },
    ],
    right: [
      { id: "b1", text: "Are you well?", key: "k-well" },
      { id: "b2", text: "thank you", key: "k-thanks" },
    ],
  },
  audio_status: "not_needed",
  trust: "verified",
  lexemes: [{ id: "ki.ni_wega" }, { id: "ki.wi_mwega" }],
};

export function lesson(items: ItemDTO[], lang = "ki"): LessonPayload {
  return {
    lesson: { id: `${lang}.u01.l01`, unit_id: `${lang}.u01`, lang, position: 1, title: "Saying hello", est_minutes: 5 },
    items,
    lesson_session_id: `session-token-${lang}`,
  };
}

export function result(over: Partial<AttemptResult> = {}): AttemptResult {
  return { verdict: "correct", correct_answer: null, tip: null, hints_used: 0, diff: [], explanation: null, lexemes: [], xp_delta: 1, ...over };
}
