/** Server-side helpers for the admin console pages (A-01). */
import { apiGet } from "@/lib/api-server";
import { FALLBACK_LANGUAGES, type Language } from "@/lib/languages";

/** Every language in the catalogue (coming soon included: Sheng has reviewers), API order. */
export async function adminLanguages(): Promise<Array<{ code: string; name: string }>> {
  const res = await apiGet<Language[]>("/v1/languages", { revalidate: 3600 });
  return (res.ok ? res.data : FALLBACK_LANGUAGES).map(({ code, name }) => ({ code, name }));
}
