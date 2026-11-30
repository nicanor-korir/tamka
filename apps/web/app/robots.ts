import type { MetadataRoute } from "next";
import { PRIVATE_PATHS, indexingAllowed, siteUrl } from "@/lib/seo";

// Read SITE_URL and SITE_INDEXING when served, not when the image was built (staging and
// production run the same image).
export const dynamic = "force-dynamic";

/**
 * L-02: /robots.txt. The public pages and the image routes are never disallowed, so link-preview
 * bots (which honour robots.txt) can always fetch og:image. With SITE_INDEXING=off the pages say
 * noindex themselves and there is no sitemap line (docs/brand.md → SEO).
 */
export default function robots(): MetadataRoute.Robots {
  const base = siteUrl();
  return {
    rules: [{ userAgent: "*", allow: "/", disallow: [...PRIVATE_PATHS] }],
    ...(indexingAllowed() ? { sitemap: `${base}/sitemap.xml` } : {}),
    host: base,
  };
}
