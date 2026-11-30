import type { Metadata } from "next";
import { apiGet } from "@/lib/api-server";
import { FALLBACK_LANGUAGES, orderLanguages, type Language } from "@/lib/languages";
import { JoinForm } from "./JoinForm";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata(
  "/reviewers/join",
  "Become a reviewer",
  "Speak a Kenyan language? Help check Tamka's lessons before learners see them.",
);

/**
 * /reviewers/join (owner decision 2026-11-23): a speaker offers to review a language. `?lang=ki`
 * preselects it (from the "Speak Gĩkũyũ? Help us build it" cards). Stores an email, the language
 * and an optional note via POST /v1/reviewer-interest; docs/09 → Reviewer interest.
 */
export default async function JoinPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
  const { lang } = await searchParams;
  const res = await apiGet<Language[]>("/v1/languages", { revalidate: 3600 });
  const languages = orderLanguages(res.ok && res.data.length > 0 ? res.data : FALLBACK_LANGUAGES);
  const initial = typeof lang === "string" && languages.some((l) => l.code === lang) ? lang : (languages[0]?.code ?? "sw");
  return <JoinForm languages={languages} initialLang={initial} />;
}
