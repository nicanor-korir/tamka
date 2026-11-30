import type { MetadataRoute } from "next";
import { PUBLIC_PAGES, siteUrl } from "@/lib/seo";

export const dynamic = "force-dynamic";

/** L-02: /sitemap.xml, the public pages only (lib/seo.ts → PUBLIC_PAGES). */
export default function sitemap(): MetadataRoute.Sitemap {
  const base = siteUrl();
  return PUBLIC_PAGES.map((p) => ({
    url: p.path === "/" ? `${base}/` : `${base}${p.path}`,
    changeFrequency: p.changeFrequency,
    priority: p.priority,
  }));
}
