/**
 * GET /v1/demo/item (docs/05-API.md → Courses and lessons → Demo item): the landing page's
 * playable sample. It carries its answer key (`correct`, the index as shown) because the landing
 * grades it in the browser and logs nothing: no session, no POST /attempts, no analytics.
 */
import type { CheckedBy, Origin } from "@/lib/trust/provenance";

export interface DemoItem {
  id: string;
  revision: number;
  type: "choose_meaning";
  /** The target-language prompt, NFC. */
  text: string;
  options: string[];
  /** Index of the correct option as shown. */
  correct: number;
  explanation?: string | null;
  audio_url?: string;
  audio_source?: "native" | "synthetic";
  trust: "verified" | "pending_review" | "ai_generated";
  origin: Origin;
  checked_by?: CheckedBy | null;
}

export interface DemoLesson {
  id: string;
  title: string;
  unit_title: string;
  lang: string;
  lang_name: string;
  est_minutes: number;
}

export interface Demo {
  item: DemoItem;
  lesson: DemoLesson;
}

export type DemoVerdict = "correct" | "incorrect";

/** The landing's own (client-only) grading: the chosen index against the key. Never posted. */
export const gradeDemo = (item: Pick<DemoItem, "correct" | "options">, choice: number): DemoVerdict =>
  choice === item.correct && choice >= 0 && choice < item.options.length ? "correct" : "incorrect";
