/**
 * L-02: schema.org JSON-LD for the landing page: the organisation, the site, and one Course per
 * language learners can take now (from GET /v1/languages, never hard-coded). Facts only: no
 * ratings, prices, social profiles or dates the app doesn't have.
 */
import type { Language } from "@/lib/languages";
import { DEFAULT_DESCRIPTION, SITE_NAME } from "@/lib/seo";

export function landingJsonLd(base: string, available: Language[]): Record<string, unknown> {
  const org = `${base}/#organization`;
  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": ["Organization", "EducationalOrganization"],
        "@id": org,
        name: SITE_NAME,
        url: `${base}/`,
        logo: `${base}/icons/icon-512.png`,
        description: DEFAULT_DESCRIPTION,
      },
      {
        "@type": "WebSite",
        "@id": `${base}/#website`,
        name: SITE_NAME,
        url: `${base}/`,
        inLanguage: "en-KE",
        publisher: { "@id": org },
      },
      ...available.map((l) => ({
        "@type": "Course",
        name: `${l.name}${l.status === "beta" ? " (beta)" : ""}`,
        description: `Voice-first ${l.name} lessons, checked by native speakers before learners see them.`,
        teaches: l.name,
        inLanguage: "en",
        isAccessibleForFree: true,
        url: `${base}/start?lang=${encodeURIComponent(l.code)}`,
        provider: { "@id": org },
      })),
    ],
  };
}

/** JSON for a <script type="application/ld+json">: `<` escaped so no text can close the tag. */
export function jsonLdScript(data: unknown): string {
  return JSON.stringify(data).replace(/</g, "\\u003c");
}
