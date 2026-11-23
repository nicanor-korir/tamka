import type { ItemTaskDetail, ReviewItem, ReviewLexeme, TaskDetail, TaskSummary } from "@/lib/trust/types";

/** Shapes mirror GET /v1/reviewer/tasks/{id} (docs/05). Texts come from content/sw/unit-02-market.json. */
export function summary(over: Partial<TaskSummary> = {}): TaskSummary {
  return {
    id: "task-1",
    kind: "new_content",
    item_id: "sw.u02.l01.i01",
    lang: "sw",
    priority: 0,
    created_at: "2026-11-20T10:00:00Z",
    reports: 0,
    preview: "tatu",
    item_type: "choose_meaning",
    approvals: 0,
    approvals_needed: 2,
    // Seed-kit lexemes: drafted with AI assistance (apps/api tamka/trust/provenance.py).
    origin: "ai_assisted",
    title: "tatu",
    title_lang: "sw",
    subtitle_en: "three",
    ...over,
  };
}

export const ITEMS: Record<string, ReviewItem> = {
  choose_meaning: {
    id: "sw.u02.l01.i01",
    revision: 1,
    type: "choose_meaning",
    prompt: { text: "tatu", audio: true },
    answer: { options: ["three", "two", "five", "four"], correct: 0 },
    explanation: null,
    trust: "pending_review",
    origin: "ai_assisted",
  },
  choose_target: {
    id: "sw.u02.l02.i03",
    revision: 1,
    type: "choose_target",
    prompt: { text_en: "tomatoes" },
    answer: { options: ["vitunguu", "nyanya", "shilingi"], correct: 1 },
    explanation: null,
    trust: "pending_review",
    origin: "ai_assisted",
  },
  listen_type: {
    id: "sw.u02.l02.i07",
    revision: 1,
    type: "listen_type",
    prompt: { audio: true, hint_en: "I want" },
    answer: { accepted: ["Nataka"], strict_diacritics: false },
    explanation: null,
    trust: "pending_review",
    origin: "ai_assisted",
    audio_url: "https://audio.example/nataka.opus",
    audio_source: "synthetic",
  },
  match_pairs: {
    id: "sw.u02.l02.i08",
    revision: 1,
    type: "match_pairs",
    prompt: { instruction: "Match the pairs" },
    answer: {
      pairs: [
        ["nyanya", "tomatoes"],
        ["vitunguu", "onions"],
      ],
    },
    explanation: null,
    trust: "pending_review",
    origin: "ai_assisted",
  },
};

/** Queue titles as the API derives them (docs/05 → reviewer queue): target text + English meaning. */
const TITLES: Record<string, Partial<TaskSummary>> = {
  choose_meaning: { title: "tatu", subtitle_en: "three" },
  choose_target: { title: "nyanya", subtitle_en: "tomatoes" },
  listen_type: { title: "Nataka", subtitle_en: "I want" },
  match_pairs: { title: "Match: nyanya, vitunguu", subtitle_en: "tomatoes, onions" },
};

export function detail(type: keyof typeof ITEMS = "choose_meaning", over: Partial<ItemTaskDetail> = {}): ItemTaskDetail {
  const item = ITEMS[type]!;
  return {
    task: summary({ item_id: item.id, item_type: item.type, preview: item.prompt.text ?? item.prompt.text_en ?? item.prompt.hint_en ?? "", ...TITLES[type] }),
    item,
    lexemes: [{ id: "sw.tatu", text: "tatu", gloss_en: "three", dialect: "standard", sources: ["seed-kit"], origin: "ai_assisted" }],
    provenance: {},
    checks: {},
    history: [],
    reports: [],
    dialects: ["standard"],
    ...over,
  };
}

/** A word task (M7-07). Strings from content/lexicon/sw.jsonl (sw.asante) and its unit-01 items. */
export function lexemeDetail(over: Partial<TaskDetail> = {}, lexeme: Partial<ReviewLexeme> = {}): TaskDetail & { lexeme: ReviewLexeme } {
  const lx: ReviewLexeme = {
    id: "sw.asante",
    lang: "sw",
    revision: 1,
    text: "Asante",
    gloss_en: "thank you",
    gloss_sw: null,
    pos: "interjection",
    dialect: "standard",
    register: "neutral",
    notes: null,
    sources: ["seed-kit"],
    origin: "ai_assisted",
    trust: "pending_review",
    checked_by: null,
    suggested: false,
    ...lexeme,
  };
  return {
    task: summary({ id: "task-word", kind: "lexeme", item_id: null, lexeme_id: lx.id, item_type: null, preview: lx.text, title: lx.text, subtitle_en: lx.gloss_en }),
    item: null,
    used_by: [
      { id: "sw.u01.l01.i03", type: "choose_meaning", preview: "Asante", trust: "verified" },
      { id: "sw.u01.l01.i08", type: "listen_type", preview: "thank you", trust: "verified" },
    ],
    lexemes: [],
    provenance: {},
    checks: {},
    history: [],
    reports: [],
    dialects: ["standard"],
    ...over,
    lexeme: lx,
  };
}
