import type { Metadata } from "next";
import { apiGet } from "@/lib/api-server";
import { FALLBACK_LANGUAGES, isAvailable, orderLanguages, type Language } from "@/lib/languages";
import { Onboarding } from "./Onboarding";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Get started");

/** /start (M3-02). `?lang=sw` preselects a language (from the landing page's language cards). */
export default async function StartPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
  const { lang } = await searchParams;
  const res = await apiGet<Language[]>("/v1/languages", { revalidate: 3600 });
  const languages = orderLanguages(res.ok && res.data.length > 0 ? res.data : FALLBACK_LANGUAGES);
  const requested = typeof lang === "string" ? languages.find((l) => l.code === lang && isAvailable(l))?.code : undefined;
  return <Onboarding languages={languages} initialLang={requested ?? null} />;
}
