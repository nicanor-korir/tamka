/** What the report sheet shows for a lesson item (M5-04): the text the learner saw, in its language. */
import { langTag } from "@/lib/lesson/language";
import { nfc } from "@/lib/lesson/text";
import type { AttemptResult, ItemDTO } from "@/lib/lesson/types";
import type { ReportTarget } from "./types";

export function reportTarget(item: ItemDTO, lang: string, result?: AttemptResult | null): ReportTarget {
  const tag = langTag(lang);
  const base = { itemId: item.id, trust: item.trust, lang };
  const lexeme = item.type === "match_pairs" ? undefined : result?.lexemes[0];
  switch (item.type) {
    case "choose_meaning":
      return { ...base, text: nfc(item.prompt.text ?? ""), textLang: tag, gloss: lexeme?.gloss_en };
    case "choose_target":
      return lexeme
        ? { ...base, text: nfc(lexeme.text), textLang: tag, gloss: lexeme.gloss_en }
        : { ...base, text: `“${item.prompt.text_en ?? ""}”` };
    case "listen_type":
      if (result?.correct_answer) return { ...base, text: nfc(result.correct_answer), textLang: tag, gloss: item.prompt.hint_en };
      return { ...base, text: item.prompt.hint_en ? `Listening: “${item.prompt.hint_en}”` : "Listening exercise" };
    default:
      return { ...base, text: item.prompt.instruction ?? "Match the pairs" };
  }
}
