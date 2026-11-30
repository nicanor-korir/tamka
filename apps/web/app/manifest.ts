import type { MetadataRoute } from "next";
import { BRAND } from "@/lib/brand";
import { DEFAULT_DESCRIPTION, SITE_NAME } from "@/lib/seo";

/** L-02: the web app manifest (/manifest.webmanifest). Colours are the light-theme tokens. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Tamka: speak Kenya's languages",
    short_name: SITE_NAME,
    description: DEFAULT_DESCRIPTION,
    start_url: "/learn",
    scope: "/",
    display: "standalone",
    background_color: BRAND.surface,
    theme_color: BRAND.surface,
    lang: "en-KE",
    categories: ["education"],
    icons: [
      { src: "/icon.svg", type: "image/svg+xml", sizes: "any", purpose: "any" },
      { src: "/icons/icon-192.png", type: "image/png", sizes: "192x192", purpose: "any" },
      { src: "/icons/icon-512.png", type: "image/png", sizes: "512x512", purpose: "any" },
      { src: "/icons/maskable-512.png", type: "image/png", sizes: "512x512", purpose: "maskable" },
    ],
  };
}
